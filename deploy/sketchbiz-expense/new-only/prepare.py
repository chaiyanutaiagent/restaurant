"""Only disposable predecessors/configuration/reference setup and new migration proof."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import uuid
from datetime import date
from decimal import Decimal
from sqlalchemy import MetaData, text
from sqlalchemy.schema import CreateIndex
from sqlalchemy.ext.asyncio import AsyncSession
from app.main import app
from app.database import Base, engine, AsyncSessionLocal
from app.models.company import Company
from app.models.branch import Branch
from app.models.restaurant import Brand, BrandBranch
from app.models.user import User, UserBranch
from app.models.role import Role, Permission
from app.models.platform import PlatformTenantProfile
from app.models.purchase import Supplier
from app.models.accounting import Account
from app.models.intake import IntakeSubmission, IntakeEvent
from app.utils.security import hash_password
from app.utils.seed_permissions import seed_default_permissions
from app.services.accounting_service import AccountingService
from app.utils.posting_rules import PostingLine
from app.sketchbiz_product.unit_of_work import CommandSession
from app.sketchbiz_product.activation_configuration import FIXED
from app.capabilities_v1.repository import metadata as policy_metadata
from activation import COMPANY, OWNER, CHECKER, APPROVAL, ROLES, configure_roles, configure_account

E = Path('/evidence')

async def predecessor():
    assert engine.url.host == '127.0.0.1' and engine.url.database == 'sketchbiz_erp_db'
    async with engine.begin() as conn:
        actual = await conn.scalar(text('SELECT system_identifier::text FROM pg_control_system()'))
        assert actual == os.environ['EXPENSE_TEST_SYSTEM']
        def create(sync):
            meta = MetaData()
            for table in Base.metadata.tables.values():
                table.to_metadata(meta)
            table = meta.tables['supplier_invoices']
            added = {'intake_submission_id', 'source_journal_id', 'source_link_hash'}
            for constraint in list(table.constraints):
                if added.intersection(column.name for column in constraint.columns) or 'intake_source_complete' in (constraint.name or ''):
                    table.constraints.remove(constraint)
            for column in added:
                table._columns.remove(table.c[column])
            seen = {}
            for table in meta.tables.values():
                for index in list(table.indexes):
                    ddl = str(CreateIndex(index).compile(dialect=sync.dialect))
                    if index.name in seen:
                        assert seen[index.name] == ddl
                        table.indexes.remove(index)
                    else:
                        seen[index.name] = ddl
            meta.create_all(sync, tables=[table for table in meta.tables.values() if not table.name.startswith('intake_')])
            policy_metadata.create_all(sync)
        await conn.run_sync(create)
        await conn.execute(text('CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)'))
        await conn.execute(text("INSERT INTO alembic_version VALUES ('recipeops0034')"))
    async with AsyncSessionLocal() as db:
        db.add(Company(id=COMPANY, name='Synthetic target composition', business_slug='sketch-biz'))
        await db.commit()
    await engine.dispose()

async def configure_and_seed():
    async with AsyncSessionLocal() as db:
        assert await db.scalar(text('SELECT version_num FROM alembic_version')) == 'sbexpense0035'
        for table in ('intake_submissions', 'intake_events', 'intake_evidence', 'intake_exports'):
            for privilege in ('SELECT', 'INSERT', 'UPDATE', 'DELETE'):
                assert await db.scalar(text('SELECT has_table_privilege(current_user,:table,:privilege)'), {'table':table,'privilege':privilege})
        await db.rollback()
    (E / 'migration-result.json').write_text(json.dumps({'status':'PASS','track':'recipeops0034 -> sbexpense0035',
        'role':'fcs_sketchbiz_ops','new_tables_runtime_read_write':True,'physical_scope':'disposable unique PG only; production verifier not run here'}))
    async with AsyncSessionLocal() as db:
        await seed_default_permissions(db)
        existing = {row.code: row for row in (await db.scalars(__import__('sqlalchemy').select(Permission))).all()}
        owner_codes = {'system.company.view', 'system.branch.view', 'accounting.invoice.create', 'accounting.report.view', 'accounting.payment.view', 'inventory.purchase.view'}
        maker_codes = {'system.company.view', 'system.branch.view', 'inventory.purchase.view'}
        passwords = {}
        for uid, name in ((OWNER, 'owner'), (CHECKER, 'checker')):
            password = 'SyntheticOnly!' + uuid.uuid4().hex
            db.add(User(id=uid, company_id=COMPANY, username='fixture.' + name, display_name='Synthetic ' + name,
                hashed_password=hash_password(password), is_active=True, is_superuser=False))
            passwords[name] = {'username': 'fixture.' + name, 'password': password, 'id': str(uid)}
        for kind, (brand, branch, business, _) in FIXED.items():
            db.add(Branch(id=uuid.UUID(branch), company_id=COMPANY, name='Synthetic ' + kind, code='SYNTH-' + kind))
            db.add(Brand(id=uuid.UUID(brand), company_id=COMPANY, name='Synthetic ' + kind, slug='synthetic-' + kind, business_type=business))
        await db.flush()
        for kind, (brand, branch, business, _) in FIXED.items():
            db.add(BrandBranch(company_id=COMPANY, brand_id=uuid.UUID(brand), branch_id=uuid.UUID(branch)))
        for rid, uid, branch, additions in ROLES:
            role = Role(id=uuid.UUID(rid), company_id=COMPANY, name='Synthetic role ' + rid,
                allowed_scope_types=['branch'], is_branch_assignable=uid == CHECKER,
                permissions=[existing[code] for code in (owner_codes if uid == OWNER else maker_codes)])
            db.add(role)
            await db.flush()
            brand, _, business, _ = next(value for value in FIXED.values() if value[1] == branch)
            db.add(UserBranch(user_id=uid, branch_id=uuid.UUID(branch), brand_id=uuid.UUID(brand),
                business_type=business, target_database=business, role_id=role.id, is_default=branch == FIXED['retail'][1]))
        db.add(PlatformTenantProfile(company_id=COMPANY, plan_code='synthetic',
            feature_flags={'erp': True}, plan_snapshot={'feature_flags': {'erp': True}}, plan_limits={}, contract_version=1))
        for code, kind, balance in [('6006', 'expense', 'debit'), ('2101', 'liability', 'credit'), ('1101', 'asset', 'debit'), ('1104', 'asset', 'debit')]:
            db.add(Account(company_id=COMPANY, code=code, name='Synthetic ' + code, account_type=kind, normal_balance=balance, is_active=True, is_header=False))
        await db.commit()
    async with CommandSession(bind=engine, expire_on_commit=False) as db:
        db.info['expense_configuration_authority'] = APPROVAL
        before = await db.scalar(text('SELECT count(*) FROM journal_entries'))
        role_delta = await configure_roles(db)
        account = await configure_account(db)
        assert await db.scalar(text('SELECT count(*) FROM journal_entries')) == before == 0
        assert await db.scalar(text('SELECT count(*) FROM account_balances')) == 0
        await AsyncSession.commit(db)
    # Prepared source state is a prerequisite, not an expense workflow replay.
    sid, supplier_id = uuid.uuid4(), uuid.uuid4()
    branch = uuid.UUID(FIXED['retail'][1]); brand = uuid.UUID(FIXED['retail'][0])
    async with AsyncSessionLocal() as db:
        db.add(Supplier(id=supplier_id, company_id=COMPANY, name='Synthetic supplier', code='SYNTH', tax_entity_type='juristic'))
        classification = dict(category='expense', description='Synthetic prepared expense', occurred_on='2026-12-01',
            supplier_name='Synthetic supplier', document_number='SYNTH-EXPENSE', subtotal='1000.00', vat_amount='0.00',
            total_amount='1000.00', payment_status='unpaid', account_code='6006', accounting_date='2026-12-01', vat_treatment='none', wht_treatment='reviewed')
        source = IntakeSubmission(id=sid, company_id=COMPANY, branch_id=branch, brand_id=brand, submitted_by=CHECKER,
            request_id=uuid.uuid4(), payload_hash='a'*64, duplicate_key='b'*64, original_text='Synthetic prepared source',
            classification=classification, status='accounting_confirmed', version=3, admin_confirmed_by=OWNER, accounting_confirmed_by=OWNER)
        db.add(source)
        await db.flush()
        journal = await AccountingService(db)._post_entry(company_id=COMPANY, branch_id=branch, user_id=OWNER,
            entry_date=date(2026, 12, 1), entry_type='manual', description='Synthetic prepared source',
            lines=[PostingLine('6006', Decimal('1000'), Decimal('0'), 'Synthetic'), PostingLine('2101', Decimal('0'), Decimal('1000'), 'Synthetic')],
            reference_type='IntakeSubmission', reference_id=str(sid))
        db.add(IntakeEvent(company_id=COMPANY, submission_id=sid, actor_id=OWNER, version=3,
            action='accounting_confirm', reason='', snapshot={'accounting_entry': {'id': str(journal.id), 'mode': 'posted'}}))
        await db.commit()
    (E / 'fixture-private.json').write_text(json.dumps({'users': passwords, 'source_id': str(sid), 'supplier_id': str(supplier_id)}, indent=2))
    (E / 'fixture-private.json').chmod(0o600)
    (E / 'configuration-result.json').write_text(json.dumps({'status': 'PASS', 'new_roles_delta': role_delta,
        'account': account, 'configuration_created_journals': False, 'opening_balances': False,
        'setup_source': 'direct prerequisite only, not repeated financial assertions'}, indent=2))

if __name__ == '__main__':
    asyncio.run(predecessor())
    result = subprocess.run(['python', '-m', 'alembic', 'upgrade', 'sbexpense0035'], cwd='/code', capture_output=True)
    (E / 'migration.log').write_bytes(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError('New target migration failed; stop without retry')
    asyncio.run(configure_and_seed())
