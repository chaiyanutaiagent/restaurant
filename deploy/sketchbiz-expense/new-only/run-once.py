"""One new-only target composition invocation. Retain failure state, never retry."""
from pathlib import Path
import ast
import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
import tokenize

ROOT = Path('/Users/user/Projects/restaurant')
P = ROOT / 'candidates/sketchbiz-expense-release-20261201'
WORK = P / 'new-only'
E = P / 'new-target-evidence'
IMAGE = 'sha256:f2722873317f9a5f9d1f98ef6a45f2091a726992f685a673ac2db3e1df293dae'

def docker(*args):
    return subprocess.run(['docker', *args], capture_output=True, check=True).stdout.decode().strip()

def main():
    assert not E.exists(), 'Do not rerun a completed or failed invocation'
    E.mkdir(mode=0o700)
    shutil.copyfile(Path('/tmp/sketchbiz-expense-live-release-20261201/deploy/sketchbiz-expense/activation.py'), WORK / 'activation.py')
    changed = json.loads((P / 'target-overlay-manifest.json').read_text())
    syntax_paths = [P / 'assembled' / name[len('backend/'):] for name in changed if name.startswith('backend/') and name.endswith('.py')]
    for path in [*WORK.glob('*.py'), *syntax_paths]:
        with tokenize.open(path) as source:
            ast.parse(source.read(), filename=str(path))
    nonce = uuid.uuid4().hex
    pg, api, net = ['expense-target-' + kind + '-' + nonce for kind in ('pg', 'api', 'net')]
    state = {'state': 'SETUP', 'nonce': nonce, 'resources': {'pg': pg, 'api': api, 'network': net},
        'old_suites_rerun': False, 'production': False, 'source_hashes': {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
            for base in [WORK, P / 'assembled'] for f in base.rglob('*.py')}}
    def save():
        (E / 'run-result.json').write_text(json.dumps(state, indent=2) + '\n')
    save()
    try:
        docker('network', 'create', '--internal', '--label', 'expense.target=' + nonce, net)
        docker('run', '-d', '--name', pg, '--label', 'expense.target=' + nonce, '--network', net,
            '--tmpfs', '/var/lib/postgresql/data', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
            '-e', 'POSTGRES_DB=sketchbiz_erp_db', 'postgres:16-alpine')
        for _ in range(60):
            if subprocess.run(['docker', 'exec', pg, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres', '-d', 'sketchbiz_erp_db'], capture_output=True).returncode == 0:
                break
            time.sleep(.25)
        else:
            raise RuntimeError('Fixture PG setup not ready; no validation started')
        docker('exec', pg, 'psql', '-U', 'postgres', '-d', 'sketchbiz_erp_db', '-v', 'ON_ERROR_STOP=1', '-c',
            'CREATE ROLE fcs_sketchbiz_ops LOGIN; ALTER DATABASE sketchbiz_erp_db OWNER TO fcs_sketchbiz_ops; GRANT EXECUTE ON FUNCTION pg_control_system() TO fcs_sketchbiz_ops;')
        system = docker('exec', pg, 'psql', '-U', 'postgres', '-d', 'sketchbiz_erp_db', '-Atc', 'SELECT system_identifier FROM pg_control_system()')
        state['postgres_system_identifier'] = system
        env = dict(PATH='/usr/local/bin:/usr/bin:/bin', PYTHONPATH='/code:/work', PYTHONDONTWRITEBYTECODE='1',
            POSTGRES_DB='sketchbiz_erp_db', POSTGRES_USER='fcs_sketchbiz_ops', POSTGRES_PASSWORD='synthetic', POSTGRES_HOST='127.0.0.1', POSTGRES_PORT='5432',
            DATABASE_URL='postgresql+asyncpg://fcs_sketchbiz_ops@127.0.0.1:5432/sketchbiz_erp_db',
            PLATFORM_DATABASE_URL='postgresql+asyncpg://fcs_sketchbiz_ops@127.0.0.1:5432/sketchbiz_erp_db',
            RESTAURANT_DATABASE_URL='postgresql+asyncpg://fcs_sketchbiz_ops@127.0.0.1:5432/sketchbiz_erp_db',
            RETAIL_DATABASE_URL='postgresql+asyncpg://fcs_sketchbiz_ops@127.0.0.1:5432/sketchbiz_erp_db',
            TAKEAWAY_DATABASE_URL='postgresql+asyncpg://fcs_sketchbiz_ops@127.0.0.1:5432/sketchbiz_erp_db',
            REDIS_URL='redis://127.0.0.1:1/0', SECRET_KEY='isolated-expense-' + nonce, ALGORITHM='HS256',
            ACCESS_TOKEN_EXPIRE_MINUTES='30', REFRESH_TOKEN_EXPIRE_DAYS='1', ENVIRONMENT='test', CORS_ORIGINS='[]',
            APP_NAME='isolated-target-composition', APP_VERSION='new-only', CELERY_BROKER_URL='memory://', CELERY_RESULT_BACKEND='cache+memory://',
            UPLOAD_DIR='/tmp/uploads', INTAKE_ENABLED='true', IDENTITY_DATABASE='legacy', UAT_AUTH_BYPASS_ENABLED='false',
            EXPENSE_TEST_NONCE=nonce, EXPENSE_TEST_SYSTEM=system)
        args = [x for k, v in env.items() for x in ['-e', k + '=' + v]]
        docker('run', '-d', '--name', api, '--label', 'expense.target=' + nonce, '--network', 'container:' + pg,
            '--read-only', '--tmpfs', '/tmp', '-v', str(P / 'assembled') + ':/code:ro',
            '-v', str(P / 'live-full') + ':/baseline:ro', '-v', str(WORK) + ':/work:ro', '-v', str(E) + ':/evidence',
            '-w', '/code', *args, '--entrypoint', '/usr/bin/env', IMAGE,
            '-i', *[k + '=' + v for k, v in env.items()], 'python', '-c', 'import time;time.sleep(86400)')
        prefix = ['docker', 'exec', api, 'env', '-i', *[k + '=' + v for k, v in env.items()]]
        state['stage'] = 'NEW_SCHEMA_AND_CONFIGURATION'
        save()
        with (E / 'prepare.log').open('wb') as log:
            prepared = subprocess.run([*prefix, 'python', '/work/prepare.py'], stdout=log, stderr=subprocess.STDOUT, timeout=180)
        state['prepare_exit_code'] = prepared.returncode
        save()
        if prepared.returncode:
            raise RuntimeError('Preparation/new schema/configuration failed; preserve state, stop without retry')
        server = 'import subprocess,time,socket\nsubprocess.Popen(["python","-m","uvicorn","fixture_app:app","--host","127.0.0.1","--port","8000","--lifespan","off"],stdout=open("/evidence/api.log","w"),stderr=subprocess.STDOUT)\nfor _ in range(60):\n try:\n  s=socket.create_connection(("127.0.0.1",8000),.2);s.close();break\n except OSError:time.sleep(.25)\nelse:raise RuntimeError("Fixture API setup failed")'
        subprocess.run([*prefix, 'python', '-c', server], capture_output=True, check=True, timeout=30)
        state['stage'] = 'NEW_TARGET_HTTP'
        save()
        with (E / 'scenario.log').open('wb') as log:
            checked = subprocess.run([*prefix, 'python', '/work/scenario.py'], stdout=log, stderr=subprocess.STDOUT, timeout=180)
        state['http_exit_code'] = checked.returncode
        save()
        if checked.returncode:
            raise RuntimeError('New target HTTP composition failed; preserve state, stop without retry')
        state['stage'] = 'NEW_FRONTEND_DELTA'
        save()
        frontend = subprocess.run(['node', str(WORK / 'frontend-delta.cjs')], capture_output=True)
        (E / 'frontend-delta.log').write_bytes(frontend.stdout + frontend.stderr)
        state['frontend_exit_code'] = frontend.returncode
        if frontend.returncode:
            raise RuntimeError('New frontend delta failed; stop without retry')
        state['state'] = 'PASS_NEW_ONLY_TARGET_COMPOSITION'
        state['retained'] = 'Synthetic internal-network fixture only; no LAN or production connection'
        save()
        print(json.dumps({k: v for k, v in state.items() if k != 'source_hashes'}))
    except BaseException:
        state['state'] = 'STOPPED_AFTER_FIRST_FAILURE'
        state['error'] = __import__('traceback').format_exc()
        save()
        raise

if __name__ == '__main__':
    main()
