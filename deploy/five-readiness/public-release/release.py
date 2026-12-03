"""Server-side static public frontend release; no application/database writes."""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

os.umask(0o077)
CORE = Path('/home/behappyaiagent/codex-releases/sketchbiz-full-cycle-20261119')
sys.path.insert(0, str(CORE))
from issuer24_ops import inspect, api, out, sha, metadata, at, LOCK
from issuer24_lifecycle import Replacement

P = Path(__file__).resolve().parent
B = P / 'backup'
V = B / 'private'
NAME = 'restaurant-pos-prod-frontend-1'
PG = 'restaurant-pos-prod-postgres-1'
BASE = 'sha256:c796618f12607afb79af06ddf64fc3eec019e3221fa1d1166244fbc05798b71d'
SUFFIX = 'public-signup-fix-20261203'
PROTECTED = ['restaurant-pos-prod-backend-1', 'restaurant-pos-prod-nginx-1', PG,
    'foodchain-retail-prod-backend-1', 'foodchain-retail-prod-gateway-1', 'foodchain-retail-prod-postgres-1',
    'sketchbiz-erp-takeaway-prod-runtime', 'sketchbiz-erp-takeaway-prod-web']

def save(path, value):
    path.write_text(json.dumps(value, indent=2, default=str) + '\n')

def filehash(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()

def protected():
    result = {name: metadata(inspect(name)) for name in PROTECTED}
    for path in ['/etc/nginx', '/usr/share/nginx/html/operator-workspaces/theloft', '/usr/share/nginx/html/index.html']:
        result['loft-gateway:' + path] = sha(out('docker', 'cp', 'foodchain-retail-prod-gateway-1:' + path, '-'))
    return result

def fingerprint():
    tables = ['companies', 'users', 'roles', 'role_permissions', 'user_branches', 'staff_role_assignments',
        'platform_tenant_profiles', 'saas_subscriptions', 'platform_signup_policies']
    queries = ["SELECT json_build_object('table','" + table + "','rows',count(*),'digest',md5(coalesce(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),''))) FROM " + table + ' t;' for table in tables]
    proc = subprocess.run(['docker', 'exec', '-i', PG, 'sh', '-c', 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d restaurant_platform_core_db -At'],
        input=('BEGIN READ ONLY;\n' + '\n'.join(queries) + '\nCOMMIT;').encode(), capture_output=True)
    if proc.returncode:
        raise RuntimeError('Readonly contract fingerprint failed; no raw payload disclosed')
    return [json.loads(line) for line in proc.stdout.decode().splitlines() if line.startswith('{')]

def verify():
    manifest = json.loads((P / 'bundle/overlay-manifest.json').read_text())
    assert manifest['base_image'] == BASE
    for path, digest in manifest['files'].items():
        assert filehash(P / 'bundle' / path) == digest, path
    return manifest

def prepare():
    assert not B.exists()
    V.mkdir(parents=True)
    manifest = verify()
    current = inspect(NAME)
    assert current['Image'] == BASE and not current['Mounts']
    assert sha(out('docker', 'exec', NAME, 'cat', '/usr/share/nginx/html/sw.js')) == manifest['base_sw']
    assert sha(out('docker', 'exec', NAME, 'cat', '/etc/nginx/conf.d/default.conf')) == manifest['base_nginx']
    receipt = {'at': at(), 'target': metadata(current), 'protected': protected(), 'data': fingerprint(), 'files': {}}
    save(V / 'container.json', current)
    for number, name in enumerate(current['Config']['Labels']['com.docker.compose.project.config_files'].split(',')):
        target = V / ('compose-' + str(number) + '.json')
        target.write_bytes(Path(name).read_bytes())
        receipt['files'][target.name] = filehash(target)
    target = V / 'frontend-image.tar'
    with target.open('wb') as file:
        subprocess.run(['docker', 'image', 'save', BASE], stdout=file, stderr=subprocess.PIPE, check=True)
    receipt['files'][target.name] = filehash(target)
    target = V / 'frontend-html.tar'
    target.write_bytes(out('docker', 'cp', NAME + ':/usr/share/nginx/html', '-'))
    receipt['files'][target.name] = filehash(target)
    target = V / 'platform-core.dump'
    with target.open('wb') as file:
        subprocess.run(['docker', 'exec', PG, 'sh', '-c', 'exec pg_dump -U "$POSTGRES_USER" -Fc restaurant_platform_core_db'], stdout=file, stderr=subprocess.PIPE, check=True)
    with target.open('rb') as file:
        catalog = subprocess.run(['docker', 'exec', '-i', PG, 'pg_restore', '--list'], stdin=file, capture_output=True, check=True).stdout
    assert b'TABLE DATA public companies' in catalog
    receipt['files'][target.name] = filehash(target)
    receipt['dump_catalog_entries'] = len(catalog.splitlines())
    receipt['rollback'] = 'Retain stopped original container and exact compose/image backup; lifecycle.rollback restores original endpoint/config and health.'
    save(B / 'receipt.json', receipt)
    tag = 'fcs-public-signup-fix:20261203'
    base_tag = 'fcs-public-signup-fix-base:20261203'
    out('docker', 'tag', BASE, base_tag)
    (P / 'Dockerfile').write_text('FROM ' + base_tag + '\nCOPY html/ /usr/share/nginx/html/\nCOPY default.conf /etc/nginx/conf.d/default.conf\n')
    result = subprocess.run(['docker', 'build', '--network=none', '--pull=false', '-f', str(P / 'Dockerfile'), '-t', tag, str(P / 'bundle')], capture_output=True)
    (V / 'image-build.log').write_bytes(result.stdout + result.stderr)
    assert result.returncode == 0, 'Image layer build failed'
    image = json.loads(out('docker', 'image', 'inspect', tag))[0]
    assert image['Config'] == json.loads(out('docker', 'image', 'inspect', BASE))[0]['Config']
    # This runs no application: validates actual immutable nginx image config.
    out('docker', 'run', '--rm', '--network=none', image['Id'], 'nginx', '-t')
    assert protected() == receipt['protected'] and fingerprint() == receipt['data']
    save(P / 'prepared.json', {'state': 'BACKUP_IMAGE_READY_NOT_DEPLOYED', 'image': image['Id'], 'base_image': BASE,
        'backup': str(B / 'receipt.json'), 'commit': (P / 'commit.txt').read_text().strip(), 'no_data_writes': True})
    print((P / 'prepared.json').read_text())

def deploy():
    assert not (P / 'deployment.json').exists()
    manifest = verify()
    receipt = json.loads((B / 'receipt.json').read_text())
    prepared = json.loads((P / 'prepared.json').read_text())
    before = json.loads((V / 'container.json').read_text())
    assert metadata(inspect(NAME)) == receipt['target']
    assert protected() == receipt['protected'] and fingerprint() == receipt['data']
    core_proof = json.loads((CORE / 'issuer24-docker-lifecycle-results.json').read_text())
    assert core_proof['count'] == 14 and core_proof['shared_core_sha256'] == sha((CORE / 'issuer24_lifecycle.py').read_bytes())
    # Do not stop while requests are active. Hold; do not loop or bypass.
    sockets = out('docker', 'exec', NAME, 'cat', '/proc/net/tcp', '/proc/net/tcp6').decode().splitlines()
    active = sum(1 for line in sockets if len(line.split()) > 3 and line.split()[1].endswith(':0050') and line.split()[3] == '01')
    recent = subprocess.run(['docker', 'logs', '--since', '30s', NAME], capture_output=True, check=True)
    requests = sum(1 for line in (recent.stdout + recent.stderr).splitlines() if b'"GET ' in line or b'"POST ' in line or b'"HEAD ' in line)
    save(P / 'idle.json', {'at': at(), 'active_http_sockets': active, 'requests_last30s': requests, 'safe': active == 0 and requests == 0})
    assert active == 0 and requests == 0, 'Recent/active frontend traffic: hold before stop'
    image = prepared['image']
    labels = before['Config']['Labels']
    paths = labels['com.docker.compose.project.config_files'].split(',')
    service = labels['com.docker.compose.service']
    command = ['docker', 'compose', '--project-directory', labels['com.docker.compose.project.working_dir'], '-p', labels['com.docker.compose.project']]
    for path in paths:
        command += ['-f', path]
    active_path = Path(paths[-1])
    old = active_path.read_bytes()
    planned = json.loads(old)
    planned['services'][service]['image'] = image
    effective = json.loads(out(*command, 'config', '--format', 'json'))
    overlay = V / 'image-only.json'
    save(overlay, {'services': {service: {'image': image}}})
    expected = copy.deepcopy(effective)
    expected['services'][service]['image'] = image
    assert json.loads(out(*command, '-f', str(overlay), 'config', '--format', 'json')) == expected
    config_hash = out(*command, '-f', str(overlay), 'config', '--hash', service).decode().split()[-1]
    config = copy.deepcopy(before['Config'])
    config['Image'] = image
    config['Labels']['com.docker.compose.image'] = image
    config['Labels']['com.docker.compose.config-hash'] = config_hash
    config['HostConfig'] = copy.deepcopy(before['HostConfig'])
    config['HostConfig']['RestartPolicy'] = {'Name': 'no', 'MaximumRetryCount': 0}
    config['NetworkingConfig'] = {'EndpointsConfig': {k: {f: v[f] for f in ['IPAMConfig', 'Aliases', 'MacAddress'] if v.get(f) is not None} for k, v in before['NetworkSettings']['Networks'].items()}}
    stage = api('POST', '/containers/create?name=' + NAME + '-' + SUFFIX + '-staged', config)['Id']
    state = {'state': 'STAGED', 'events': [], 'commit': prepared['commit'], 'old_id': before['Id'], 'new_id': stage}
    def journal(event, data):
        state['events'].append({'at': at(), 'event': event, **data})
        save(P / 'deployment.json', state)
    def health(baseline=False):
        current = inspect(NAME)
        ip = next(iter(current['NetworkSettings']['Networks'].values()))['IPAddress']
        wanted = sha(out('docker', 'exec', before['Id'], 'cat', '/usr/share/nginx/html/index.html')) if baseline else filehash(P / 'bundle/html/index.html')
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                request = urllib.request.Request('http://' + ip + '/index.html', headers={'Host': 'app.foodchainservice.com'})
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=1) as response:
                    assert response.status == 200 and sha(response.read()) == wanted
                    return
            except Exception:
                time.sleep(.5)
        raise RuntimeError('Release health deadline')
    def pin(data):
        temp = active_path.with_suffix('.public-marketing-tmp')
        temp.write_bytes(data)
        temp.chmod(active_path.stat().st_mode & 0o777)
        temp.replace(active_path)
    replacement = Replacement(before, stage, NAME, NAME + '-before-' + SUFFIX, NAME + '-' + SUFFIX + '-failed', image, config_hash, health, journal)
    try:
        replacement.validate_stage()
        replacement.cutover(lambda: pin((json.dumps(planned, indent=2) + '\n').encode()))
        for path, digest in manifest['files'].items():
            target = '/etc/nginx/conf.d/default.conf' if path == 'default.conf' else '/usr/share/nginx/' + path
            assert sha(out('docker', 'exec', NAME, 'cat', target)) == digest, path
        assert protected() == receipt['protected'] and fingerprint() == receipt['data']
        state.update(state='HEALTHY_DEPLOYED', at=at(), image=image, protected_unchanged=True, customer_grants_data_unchanged=True,
            old_assets_retained=True, old_container_retained_stopped=True, uat_deployed=False, browser_visual_verified=False,
            financial_transactions=False, signup_submissions=False, shared_frontend_swapped=True)
        save(P / 'deployment.json', state)
        print(json.dumps({k: v for k, v in state.items() if k != 'events'}))
    except BaseException:
        (V / 'failure.txt').write_text(__import__('traceback').format_exc())
        if inspect(before['Id'])['State']['Running'] and inspect(before['Id'])['Name'] == '/' + NAME and inspect(stage)['State']['Status'] == 'created':
            api('DELETE', '/containers/' + stage, expected=(204,))
            state['state'] = 'HELD_NO_STOP'
        else:
            replacement.health = lambda: health(True)
            replacement.rollback(lambda: pin(old))
            state['state'] = 'ROLLED_BACK_HEALTHY'
        save(P / 'deployment.json', state)
        raise

if __name__ == '__main__':
    with LOCK.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        {'prepare': prepare, 'deploy': deploy}[sys.argv[1]]()
