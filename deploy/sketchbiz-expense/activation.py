"""Approved configuration A only; caller verifies database authority and commits.

No endpoint, startup seed, customer wizard, payment or opening balance.
"""
import uuid
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.models.role import Role, Permission
from app.models.user import User, UserBranch
from app.models.staff_assignment import StaffRoleAssignment
from app.models.accounting import Account
from app.models.audit import AuditLog
from app.schemas.user_mgmt import RoleUpdateFull
from app.schemas.accounting import AccountCreate
from app.services.admin_service import AdminService
from app.services.accounting_service import AccountingService
from app.services.document_lifecycle_service import document_lock
from app.sketchbiz_product.unit_of_work import CommandSession

APPROVAL = 'SKETCHBIZ-EXPENSE-A-2103-20261201'
COMPANY = uuid.UUID('1b8a1818-44d6-4d5f-9d22-e5e17b23c081')
OWNER = uuid.UUID('8f44303f-1146-4026-81b0-ee42bcf7cbcf')
CHECKER = uuid.UUID('30768fdd-1c99-4284-bf3a-ec46ef2e0e05')
ROLES = [
    ('95d23be7-33d5-4590-a2fa-edc4709a8d45', OWNER, '56605ba7-776b-48ba-8f21-87f8c369551a', ['intake.admin.review', 'intake.accounting.review', 'accounting.payment.create']),
    ('19f2676c-1ddf-4779-952d-218b78a1509f', OWNER, '9d64f015-45da-420b-8826-2f29ef29f5a1', ['intake.admin.review', 'intake.accounting.review', 'accounting.payment.create']),
    ('ccf386b2-7422-4ffd-8807-2ca5aa9ddf7d', OWNER, '5274a72a-26e9-43cb-836b-693f9e5e605f', ['intake.admin.review', 'intake.accounting.review', 'accounting.payment.create']),
    ('7fbbedb5-3d3b-405d-9614-1c9a2c800706', CHECKER, '56605ba7-776b-48ba-8f21-87f8c369551a', ['intake.submit']),
    ('c71f2dfa-ccbe-41a7-817e-8eb453e719c8', CHECKER, '9d64f015-45da-420b-8826-2f29ef29f5a1', ['intake.submit']),
    ('8abb7197-420b-4f14-8394-400bda49c663', CHECKER, '5274a72a-26e9-43cb-836b-693f9e5e605f', ['intake.submit']),
]
CATALOG = {
    'intake.submit': 'Submit business evidence',
    'intake.admin.review': 'Review business intake',
    'intake.accounting.review': 'Review intake classification',
}

def authority(db):
    if not isinstance(db, CommandSession) or db.info.get('expense_configuration_authority') != APPROVAL:
        raise RuntimeError('Explicit reviewed expense configuration authority required')

async def configure_roles(db):
    authority(db)
    await document_lock(db, COMPANY, 'expense_configuration', APPROVAL)
    for code, name in CATALOG.items():
        permission = await db.scalar(select(Permission).where(Permission.code == code))
        if permission is None:
            db.add(Permission(code=code, name=name, module='intake'))
        elif permission.module != 'intake':
            raise RuntimeError('Permission catalog collision: ' + code)
    await db.flush()
    changes = []
    for rid, uid, bid, additions in sorted(ROLES):
        role_id, branch_id = uuid.UUID(rid), uuid.UUID(bid)
        role = await db.scalar(select(Role).where(Role.id == role_id, Role.company_id == COMPANY,
            Role.deleted_at.is_(None)).options(selectinload(Role.permissions)).with_for_update())
        if role is None or role.is_system or role.allowed_scope_types != ['branch']:
            raise RuntimeError('Existing branch role identity changed')
        user = await db.get(User, uid)
        if user is None or user.company_id != COMPANY or not user.is_active or user.is_superuser or user.deleted_at is not None:
            raise RuntimeError('Approved existing actor identity changed')
        legacy = (await db.execute(select(UserBranch.user_id, UserBranch.branch_id).where(
            UserBranch.role_id == role_id, UserBranch.deleted_at.is_(None)))).all()
        assignments = (await db.execute(select(StaffRoleAssignment.user_id, StaffRoleAssignment.branch_id, StaffRoleAssignment.scope_type).where(
            StaffRoleAssignment.role_id == role_id, StaffRoleAssignment.revoked_at.is_(None)))).all()
        if not legacy and not assignments:
            raise RuntimeError('Approved role has no existing assignment')
        if any(u != uid or b != branch_id for u, b in legacy) or any(u != uid or b != branch_id or level != 'branch' for u, b, level in assignments):
            raise RuntimeError('Role is not exclusive to the approved actor and branch')
        before = {permission.code for permission in role.permissions}
        if '*' in before:
            raise RuntimeError('Unexpected wildcard; do not expand configuration')
        needed = set(additions) - before
        if needed:
            selected = (await db.scalars(select(Permission).where(Permission.code.in_(before | set(additions))))).all()
            if {permission.code for permission in selected} != before | set(additions):
                raise RuntimeError('Required existing permission is missing')
            await AdminService(db).update_role(role_id, COMPANY, RoleUpdateFull(permission_ids=[permission.id for permission in selected]))
            db.add(AuditLog(company_id=COMPANY, user_id=None, branch_id=branch_id,
                action='sketchbiz.expense.role.configure', resource='ApprovedTeamConfiguration', resource_id=rid,
                new_value={'approval': APPROVAL, 'actor_id': str(uid), 'added': sorted(needed),
                    'before': sorted(before), 'after': sorted(before | set(additions)), 'operator_kind': 'server_maintenance'}))
        changes.append({'role_id': rid, 'branch_id': bid, 'actor_id': str(uid), 'added': sorted(needed)})
    await db.flush()
    return changes

async def configure_account(db):
    authority(db)
    await document_lock(db, COMPANY, 'accounting', 'posting')
    rows = (await db.scalars(select(Account).where(Account.company_id == COMPANY, Account.code == '2103').with_for_update())).all()
    proof = await db.scalar(select(AuditLog).where(AuditLog.company_id == COMPANY,
        AuditLog.action == 'sketchbiz.expense.account.configure', AuditLog.resource_id == APPROVAL))
    expected = ('ภาษีหัก ณ ที่จ่ายค้างจ่าย', 'liability', None, 'credit', None, False, True, False, None)
    if rows:
        if len(rows) != 1:
            raise RuntimeError('Account 2103 collision')
        account = rows[0]
        identity = (account.name, account.account_type, account.account_subtype, account.normal_balance,
            account.parent_id, account.is_header, account.is_active, account.is_system, account.deleted_at)
        if identity != expected or not proof or (proof.new_value or {}).get('account_id') != str(account.id):
            raise RuntimeError('Existing 2103 differs from approved configuration; do not adopt or overwrite')
        return {'created': False, 'account_id': str(account.id), 'code': '2103'}
    if proof:
        raise RuntimeError('Configured account missing; inspect before recovery')
    account = await AccountingService(db).create_account(COMPANY, AccountCreate(code='2103', name=expected[0],
        account_type='liability', normal_balance='credit', parent_id=None, is_header=False, is_active=True))
    db.add(AuditLog(company_id=COMPANY, user_id=None, action='sketchbiz.expense.account.configure',
        resource='ApprovedTeamConfiguration', resource_id=APPROVAL,
        new_value={'approval': APPROVAL, 'account_id': str(account.id), 'code': '2103',
            'operator_kind': 'server_maintenance', 'opening_balance_created': False,
            'historical_journals_changed': False, 'scope': ['SBP-R01', 'SBP-T01', 'SBP-D01']}))
    await db.flush()
    return {'created': True, 'account_id': str(account.id), 'code': '2103'}
