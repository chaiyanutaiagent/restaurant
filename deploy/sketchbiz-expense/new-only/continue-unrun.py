"""Continue only checks not reached after the missing baseline-asset setup stop."""
from pathlib import Path
import hashlib
import json
import subprocess

P = Path(__file__).resolve().parents[1]
E = P / 'new-target-evidence'
WORK = P / 'new-only'

def main():
    assert not (E / 'http-result.json').exists(), 'HTTP checks already started; do not repeat'
    assert not (E / 'continuation-result.json').exists()
    prior = json.loads((E / 'run-result.json').read_text())
    assert prior['prepare_exit_code'] == 0
    for name in ['migration-result.json', 'configuration-result.json']:
        assert json.loads((E / name).read_text())['status'] == 'PASS'
    container = prior['resources']['api']
    data = json.loads(subprocess.check_output(['docker', 'inspect', container]))[0]
    assert data['Config']['Labels']['expense.target'] == prior['nonce']
    keys = 'PATH PYTHONPATH PYTHONDONTWRITEBYTECODE POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD POSTGRES_HOST POSTGRES_PORT DATABASE_URL PLATFORM_DATABASE_URL RESTAURANT_DATABASE_URL RETAIL_DATABASE_URL TAKEAWAY_DATABASE_URL REDIS_URL SECRET_KEY ALGORITHM ACCESS_TOKEN_EXPIRE_MINUTES REFRESH_TOKEN_EXPIRE_DAYS ENVIRONMENT CORS_ORIGINS APP_NAME APP_VERSION CELERY_BROKER_URL CELERY_RESULT_BACKEND UPLOAD_DIR INTAKE_ENABLED IDENTITY_DATABASE UAT_AUTH_BYPASS_ENABLED EXPENSE_TEST_NONCE EXPENSE_TEST_SYSTEM'.split()
    actual = dict(item.split('=', 1) for item in data['Config']['Env'])
    env = {key: actual[key] for key in keys}
    assert env['EXPENSE_TEST_NONCE'] == prior['nonce'] and env['SECRET_KEY'] == 'isolated-expense-' + prior['nonce']
    prefix = ['docker', 'exec', container, 'env', '-i', *[key + '=' + value for key, value in env.items()]]
    result = {'state': 'SETUP', 'reused_passed': ['migration-result.json', 'configuration-result.json'],
        'old_suites_rerun': False, 'python_application_bytes_changed': False,
        'commands': ['start fixture_app on existing isolated DB', 'python /work/scenario.py', 'node frontend-delta.cjs']}
    def save():
        (E / 'continuation-result.json').write_text(json.dumps(result, indent=2) + '\n')
    save()
    try:
        server = 'import subprocess,time,socket\nsubprocess.Popen(["python","-m","uvicorn","fixture_app:app","--host","127.0.0.1","--port","8000","--lifespan","off"],stdout=open("/evidence/api-after-assets.log","w"),stderr=subprocess.STDOUT)\nfor _ in range(60):\n try:\n  s=socket.create_connection(("127.0.0.1",8000),.2);s.close();break\n except OSError:time.sleep(.25)\nelse:raise RuntimeError("Fixture API setup failed")'
        started = subprocess.run([*prefix, 'python', '-c', server], capture_output=True, timeout=30)
        if started.returncode:
            raise RuntimeError('Fixture API remains unavailable; no HTTP checks started')
        result['state'] = 'HTTP_STARTED'
        save()
        with (E / 'scenario.log').open('wb') as log:
            checked = subprocess.run([*prefix, 'python', '/work/scenario.py'], stdout=log, stderr=subprocess.STDOUT, timeout=180)
        result['http_exit_code'] = checked.returncode
        if checked.returncode:
            raise RuntimeError('New target HTTP check failed; no retry')
        frontend = subprocess.run(['node', str(WORK / 'frontend-delta.cjs')], capture_output=True)
        (E / 'frontend-delta.log').write_bytes(frontend.stdout + frontend.stderr)
        result['frontend_exit_code'] = frontend.returncode
        if frontend.returncode:
            raise RuntimeError('New frontend delta failed; no retry')
        result['state'] = 'PASS_ALL_NEW_ONLY_GROUPS'
        result['continuation_sources'] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in WORK.iterdir() if f.is_file()}
        save()
        print(json.dumps({k: v for k, v in result.items() if k != 'continuation_sources'}))
    except BaseException:
        result['state'] = 'STOPPED_AFTER_FIRST_FAILURE'
        result['error'] = __import__('traceback').format_exc()
        save()
        raise

if __name__ == '__main__':
    main()
