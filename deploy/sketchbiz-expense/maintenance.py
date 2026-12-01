"""Server-only approved schema/configuration. Never submit an expense/payment."""
import asyncio
import importlib.util
import json
from pathlib import Path
import sys
sys.path.insert(0, '/app')
from sqlalchemy import create_engine, text, select
from sqlalchemy.ext.asyncio import AsyncSession
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from app.config import settings
from app.database import Base, platform_engine, engine
import app.models
from app.sketchbiz_product.unit_of_work import CommandSession
from app.services.auth_service import AuthService
from app.models.user import User
from activation import COMPANY, OWNER, CHECKER, APPROVAL, ROLES, configure_roles, configure_account

SYSTEM = '7700809504367194146'

def check_identity(row, database, role):
    if tuple(row) != (SYSTEM, database, role):
        raise RuntimeError('Exact approved physical database authority required')

def migrate():
    sync_engine = create_engine(settings.database_url_sync)
    with sync_engine.begin() as connection:
        connection.execute(text("SET LOCAL lock_timeout='5s'"))
        connection.execute(text("SET LOCAL statement_timeout='60s'"))
        check_identity(connection.execute(text('SELECT (SELECT system_identifier::text FROM pg_control_system()),current_database(),current_user')).one(), 'sketchbiz_erp_db', 'fcs_sketchbiz_ops')
        if connection.scalar(text('SELECT count(*) FROM companies WHERE id=:company'), {'company': COMPANY}) != 1 or connection.scalar(text('SELECT count(*) FROM companies WHERE id<>:company'), {'company': COMPANY}):
            raise RuntimeError('Exact sole Sketchbiz company reference required')
        context = MigrationContext.configure(connection, opts={'target_metadata': Base.metadata})
        current = context.get_current_revision()
        if current == 'sbexpense0035':
            return {'state': 'ALREADY_APPLIED', 'version': current}
        if current != 'recipeops0034':
            raise RuntimeError('ERP migration track drift')
        spec = importlib.util.spec_from_file_location('expense_revision', '/app/alembic/versions/sbexpense0035_intake_bridge.py')
        revision = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(revision)
        # Actual approved wrapper/helpers and Alembic stamping, in the SAME
        # physically verified transaction. No env.py second connection or backfill.
        with Operations.context(context):
            revision.upgrade()
        config = Config('/app/alembic.ini')
        config.set_main_option('script_location', '/app/alembic')
        context.stamp(ScriptDirectory.from_config(config), 'sbexpense0035')
        for table in ('intake_submissions', 'intake_events', 'intake_evidence', 'intake_exports'):
            for privilege in ('SELECT', 'INSERT', 'UPDATE', 'DELETE'):
                if not connection.scalar(text('SELECT has_table_privilege(current_user,:table,:privilege)'), {'table': table, 'privilege': privilege}):
                    raise RuntimeError('Normal runtime lacks new-table privileges')
    sync_engine.dispose()
    return {'state': 'ADDITIVE_SCHEMA_APPLIED', 'from': 'recipeops0034', 'to': 'sbexpense0035', 'backfill': False}

async def role_configuration():
    async with CommandSession(bind=platform_engine, expire_on_commit=False) as db:
        await db.execute(text('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE'))
        await db.execute(text("SET LOCAL lock_timeout='5s'"))
        await db.execute(text("SET LOCAL statement_timeout='60s'"))
        check_identity((await db.execute(text('SELECT (SELECT system_identifier::text FROM pg_control_system()),current_database(),current_user'))).one(), 'restaurant_platform_core_db', 'foodchain_retail')
        db.info['expense_configuration_authority'] = APPROVAL
        result = await configure_roles(db)
        await AsyncSession.commit(db)
    return {'state': 'APPROVED_A_ROLE_DELTA_APPLIED', 'roles': result,
        'new_users': False, 'new_assignments': False, 'normal_sessions_invalidated_by_existing_service': True}

async def account_configuration():
    async with CommandSession(bind=engine, expire_on_commit=False) as db:
        await db.execute(text("SET LOCAL lock_timeout='5s'"))
        await db.execute(text("SET LOCAL statement_timeout='60s'"))
        check_identity((await db.execute(text('SELECT (SELECT system_identifier::text FROM pg_control_system()),current_database(),current_user'))).one(), 'sketchbiz_erp_db', 'fcs_sketchbiz_ops')
        if await db.scalar(text('SELECT count(*) FROM companies WHERE id=:company'), {'company': COMPANY}) != 1:
            raise RuntimeError('Sketchbiz company missing')
        db.info['expense_configuration_authority'] = APPROVAL
        result = await configure_account(db)
        await AsyncSession.commit(db)
    return {'state': 'APPROVED_2103_CONFIGURED', **result, 'opening_balance': False, 'payment': False}

async def verify():
    result = {'roles': [], 'schema': {}, 'payment_executed': False}
    async with CommandSession(bind=platform_engine, expire_on_commit=False) as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        check_identity((await db.execute(text('SELECT (SELECT system_identifier::text FROM pg_control_system()),current_database(),current_user'))).one(), 'restaurant_platform_core_db', 'foodchain_retail')
        for uid, label in ((OWNER, 'owner'), (CHECKER, 'checker')):
            user = await db.get(User, uid)
            for bid in sorted({row[2] for row in ROLES}):
                permissions, *_ = await AuthService(db).get_user_permissions(user, __import__('uuid').UUID(bid))
                expected = {'intake.admin.review','intake.accounting.review','accounting.payment.create'} if uid == OWNER else {'intake.submit'}
                if not expected <= set(permissions):
                    raise RuntimeError('Approved existing actor permission resolution incomplete')
                result['roles'].append({'actor': label, 'branch_id': bid, 'approved_permissions': sorted(expected)})
        await db.rollback()
    async with CommandSession(bind=engine, expire_on_commit=False) as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        check_identity((await db.execute(text('SELECT (SELECT system_identifier::text FROM pg_control_system()),current_database(),current_user'))).one(), 'sketchbiz_erp_db', 'fcs_sketchbiz_ops')
        result['schema']['version'] = await db.scalar(text('SELECT version_num FROM alembic_version'))
        if result['schema']['version'] != 'sbexpense0035':
            raise RuntimeError('Schema version mismatch')
        result['account_2103'] = dict((await db.execute(text("SELECT code,name,account_type,normal_balance,is_active,is_header FROM accounts WHERE company_id=:company AND code='2103'"), {'company': COMPANY})).mappings().one())
        if (result['account_2103']['account_type'], result['account_2103']['normal_balance'], result['account_2103']['is_active'], result['account_2103']['is_header']) != ('liability','credit',True,False):
            raise RuntimeError('Account 2103 identity mismatch')
        await db.rollback()
    result['state'] = 'READONLY_ACTIVATION_CONFIRMED'
    return result

if __name__ == '__main__':
    try:
        command = sys.argv[1]
        if command == 'migrate':
            response = migrate()
        else:
            response = asyncio.run({'roles': role_configuration, 'account': account_configuration, 'verify': verify}[command]())
        print(json.dumps(response, default=str))
    except BaseException:
        # Only generic failure is returned. Docker logs remain private on server.
        import traceback
        traceback.print_exc(file=sys.stderr)
        raise SystemExit(1)
