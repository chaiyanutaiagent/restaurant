"""Fixture cleanup correction and the frontend delta never reached previously."""
from pathlib import Path
import hashlib
import json
import subprocess

P = Path(__file__).resolve().parents[1]
E = P / 'new-target-evidence'

def main():
    assert not (E / 'finish-result.json').exists()
    result = json.loads((E / 'http-result.json').read_text())
    assert len(result['groups']) == 4 and 'bind parameter' in result['failure']
    assert not (E / 'frontend-delta.log').exists()
    prior = json.loads((E / 'run-result.json').read_text())
    data = json.loads(subprocess.check_output(['docker', 'inspect', prior['resources']['api']]))[0]
    assert data['Config']['Labels']['expense.target'] == prior['nonce']
    # All environment values belong to this synthetic disposable container only.
    values = dict(item.split('=', 1) for item in data['Config']['Env'])
    assert values['SECRET_KEY'] == 'isolated-expense-' + prior['nonce']
    keys = 'PATH PYTHONPATH PYTHONDONTWRITEBYTECODE POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD POSTGRES_HOST POSTGRES_PORT DATABASE_URL PLATFORM_DATABASE_URL RESTAURANT_DATABASE_URL RETAIL_DATABASE_URL TAKEAWAY_DATABASE_URL REDIS_URL SECRET_KEY ALGORITHM ACCESS_TOKEN_EXPIRE_MINUTES REFRESH_TOKEN_EXPIRE_DAYS ENVIRONMENT CORS_ORIGINS APP_NAME APP_VERSION CELERY_BROKER_URL CELERY_RESULT_BACKEND UPLOAD_DIR INTAKE_ENABLED IDENTITY_DATABASE UAT_AUTH_BYPASS_ENABLED EXPENSE_TEST_NONCE EXPENSE_TEST_SYSTEM'.split()
    prefix = ['docker', 'exec', prior['resources']['api'], 'env', '-i', *[key + '=' + values[key] for key in keys]]
    cleanup = '''import asyncio
from sqlalchemy import update
from app.database import AsyncSessionLocal
from app.models.platform import PlatformTenantProfile
from activation import COMPANY
async def main():
 async with AsyncSessionLocal() as db:
  await db.execute(update(PlatformTenantProfile).where(PlatformTenantProfile.company_id==COMPANY).values(feature_flags={'erp':True}))
  await db.commit()
asyncio.run(main())
'''
    fixed = subprocess.run([*prefix, 'python', '-c', cleanup], capture_output=True)
    if fixed.returncode:
        (E / 'cleanup-failure-private.txt').write_bytes(fixed.stderr)
        raise RuntimeError('Fixture-only cleanup remains blocked; no HTTP rerun')
    frontend = subprocess.run(['node', str(P / 'new-only/frontend-delta.cjs')], capture_output=True)
    (E / 'frontend-delta.log').write_bytes(frontend.stdout + frontend.stderr)
    record = {'fixture_cleanup': 'RESTORED_WITH_TYPED_ORM_PARAMETER', 'http_assertion_groups_reused': result['groups'],
        'http_requests_repeated': False, 'migration_configuration_repeated': False, 'build_repeated': False,
        'frontend_exit_code': frontend.returncode, 'frontend_source_sha256': hashlib.sha256((P / 'new-only/frontend-delta.cjs').read_bytes()).hexdigest()}
    record['status'] = 'PASS_ALL_NEW_ONLY_GROUPS' if frontend.returncode == 0 else 'STOPPED_FRONTEND_DELTA_FAILURE'
    (E / 'finish-result.json').write_text(json.dumps(record, indent=2) + '\n')
    if frontend.returncode:
        raise RuntimeError('Frontend delta failed; stop without rerun')
    print(json.dumps(record))

if __name__ == '__main__':
    main()
