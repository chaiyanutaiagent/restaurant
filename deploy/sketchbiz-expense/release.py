"""Dedicated Sketchbiz expense release; immutable layers and reviewed lifecycle."""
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
sys.path.insert(0, '/home/behappyaiagent/codex-releases/sketchbiz-d01-dual-use-20261125')
import release_common as rc
from issuer24_lifecycle import Replacement

P = Path(__file__).resolve().parent
V = P / 'backup/private'
BASE = {'runtime': 'sha256:4b70455459fb6c2191587ba11ccd757e4408fdb9f70ceb0df7b6494864e76df9',
    'owner': 'sha256:2a8ee9a72ac837ca00ea351f4183916d03114afb33d5ba995f8d2225affb3f7f'}
rc.EXPECTED_RUNTIME = BASE['runtime']
SUFFIX = 'expense-20261201'
SYSTEM = '7700809504367194146'
COMPANY = '1b8a1818-44d6-4d5f-9d22-e5e17b23c081'
ROLES = ['95d23be7-33d5-4590-a2fa-edc4709a8d45','19f2676c-1ddf-4779-952d-218b78a1509f','ccf386b2-7422-4ffd-8807-2ca5aa9ddf7d','7fbbedb5-3d3b-405d-9614-1c9a2c800706','c71f2dfa-ccbe-41a7-817e-8eb453e719c8','8abb7197-420b-4f14-8394-400bda49c663']

def save(path, value):
    path.write_text(json.dumps(value, indent=2, default=str) + '\n')

def filehash(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()

def protected():
    names = ['restaurant-pos-prod-backend-1','restaurant-pos-prod-frontend-1','restaurant-pos-prod-nginx-1',
        'restaurant-pos-prod-postgres-1','foodchain-retail-prod-backend-1','foodchain-retail-prod-gateway-1','foodchain-retail-prod-postgres-1']
    result = {name: rc.metadata(rc.inspect(name)) for name in names}
    for path in ['/etc/nginx','/usr/share/nginx/html/operator-workspaces/theloft','/usr/share/nginx/html/index.html']:
        result['loft-gateway:' + path] = rc.sha(rc.out('docker','cp','foodchain-retail-prod-gateway-1:' + path,'-'))
    return result

def data_facts():
    # Hashes only. Project nullable schema additions out of historical AP rows.
    code = '''import asyncio,json
from sqlalchemy import text
from app.database import PlatformSessionLocal,AsyncSessionLocal
async def digest(db,table,where='TRUE',omit=()):
 expr='to_jsonb(t)'+''.join("-'"+column+"'" for column in omit)
 return dict((await db.execute(text("SELECT count(*) rows,md5(coalesce(string_agg(md5(("+expr+")::text),'' ORDER BY md5(("+expr+")::text)),'')) digest FROM "+table+" t WHERE "+where))).mappings().one())
async def main():
 result={}
 async with AsyncSessionLocal() as db:
  await db.execute(text('SET TRANSACTION READ ONLY'))
  for table in ['sale_orders','stock_movements','journal_entries','journal_lines','account_balances','supplier_invoices','ap_payments','ap_payment_allocations','wht_certificates','tax_ledger_entries','sketchbiz_product_commands_v1','business_shop_operation_outcomes_v1','sketchbiz_product_receipt_snapshots_v1','business_capability_workspaces_v1','business_capability_policies_v1']:
   result['operations:'+table]=await digest(db,table,omit=('intake_submission_id','source_journal_id','source_link_hash') if table=='supplier_invoices' else ())
  result['existing_accounts']=await digest(db,'accounts',"code <> '2103'")
  await db.rollback()
 async with PlatformSessionLocal() as db:
  await db.execute(text('SET TRANSACTION READ ONLY'))
  ids=__ROLE_IDS__
  for table in ['user_branches','staff_role_assignments','platform_tenant_profiles']:
   result['identity:'+table]=await digest(db,table)
  result['other_roles']=await digest(db,'roles',"id::text NOT IN ("+ids+")")
  result['other_role_permissions']=await digest(db,'role_permissions',"role_id::text NOT IN ("+ids+")")
  result['other_users']=await digest(db,'users',"id::text NOT IN ('8f44303f-1146-4026-81b0-ee42bcf7cbcf','30768fdd-1c99-4284-bf3a-ec46ef2e0e05')")
  await db.rollback()
 print(json.dumps(result))
asyncio.run(main())
'''.replace('__ROLE_IDS__', repr(','.join("'" + role + "'" for role in ROLES)))
    return rc.python(rc.RUNTIME, code)

def mounted():
    return {m['Destination']: rc.sha(rc.out('docker','exec',rc.RUNTIME,'cat',m['Destination'])) for m in rc.inspect(rc.RUNTIME)['Mounts'] if m['Destination'].startswith(('/run/config/','/run/secrets/'))}

def verify_bundle():
    manifest = json.loads((P / 'manifest.json').read_text())
    for name, entry in manifest['backend'].items():
        assert filehash(P / 'runtime' / name) == entry['after'], name
    for name, digest in manifest['owner'].items():
        assert filehash(P / 'owner' / name) == digest, name
    return manifest

def prepare():
    assert not (P / 'backup').exists()
    V.mkdir(parents=True)
    manifest = verify_bundle()
    before = {role: rc.inspect(name) for role, name in rc.NAMES.items()}
    for role in BASE:
        assert before[role]['Image'] == BASE[role]
        for path in before[role]['Config']['Labels']['com.docker.compose.project.config_files'].split(','):
            (V / (role + '-compose-' + hashlib.sha256(path.encode()).hexdigest()[:12] + '.json')).write_bytes(Path(path).read_bytes())
        save(V / (role + '-container.json'), before[role])
        with (V / (role + '-image.tar')).open('wb') as file:
            subprocess.run(['docker','image','save',BASE[role]], stdout=file, stderr=subprocess.PIPE, check=True)
    receipt = {'at': rc.at(), 'protected': protected(), 'data': data_facts(), 'mounted': mounted(),
        'targets': {role: rc.metadata(value) for role, value in before.items()}, 'files': {}}
    for name, entry in manifest['backend'].items():
        if entry['before'] is None:
            rc.out('docker','exec',rc.RUNTIME,'test','!','-e','/app/' + name)
        else:
            assert rc.sha(rc.out('docker','exec',rc.RUNTIME,'cat','/app/' + name)) == entry['before'], name
    for role, source in [('runtime', '/app/app'), ('owner', '/usr/share/nginx/html')]:
        (V / (role + '-files.tar')).write_bytes(rc.out('docker','cp',rc.NAMES[role] + ':' + source,'-'))
    holders = []
    for pg in ['restaurant-pos-prod-postgres-1','foodchain-retail-prod-postgres-1']:
        result = subprocess.run(['docker','exec',pg,'sh','-c','psql -X -U "$POSTGRES_USER" -d postgres -Atc "SELECT system_identifier FROM pg_control_system()"'], capture_output=True)
        if result.returncode == 0 and result.stdout.decode().strip() == SYSTEM:
            holders.append(pg)
    assert len(holders) == 1, 'Exact physical PostgreSQL authority required'
    receipt['postgres'] = holders[0]
    for database in ['sketchbiz_erp_db','restaurant_platform_core_db']:
        target = V / (database + '.dump')
        with target.open('wb') as file:
            subprocess.run(['docker','exec',holders[0],'sh','-c','exec pg_dump -U "$POSTGRES_USER" -Fc ' + database], stdout=file, stderr=subprocess.PIPE, check=True)
        with target.open('rb') as file:
            catalog = subprocess.run(['docker','exec','-i',holders[0],'pg_restore','--list'], stdin=file, capture_output=True, check=True).stdout
        assert b'TABLE DATA public companies' in catalog
    receipt['files'] = {file.name: {'bytes': file.stat().st_size, 'sha256': filehash(file)} for file in V.iterdir() if file.is_file()}
    save(P / 'backup/receipt.json', receipt)
    images = {}
    for role in BASE:
        directory = P / role
        base_tag = 'fcs-sketchbiz-expense-' + role + '-base:20261201'
        rc.out('docker','tag',BASE[role],base_tag)
        destination = '/app/' if role == 'runtime' else '/usr/share/nginx/html/'
        dockerfile = P / (role + '.Dockerfile')
        dockerfile.write_text('FROM ' + base_tag + '\nCOPY . ' + destination + '\n')
        tag = 'fcs-sketchbiz-expense-' + role + ':20261201'
        build = subprocess.run(['docker','build','--network=none','--pull=false','-f',str(dockerfile),'-t',tag,str(directory)], capture_output=True)
        (V / (role + '-build.log')).write_bytes(build.stdout + build.stderr)
        assert build.returncode == 0
        image = json.loads(rc.out('docker','image','inspect',tag))[0]
        assert image['Config'] == json.loads(rc.out('docker','image','inspect',BASE[role]))[0]['Config']
        assert image['RootFS']['Layers'][:len(json.loads(rc.out('docker','image','inspect',BASE[role]))[0]['RootFS']['Layers'])] == json.loads(rc.out('docker','image','inspect',BASE[role]))[0]['RootFS']['Layers']
        images[role] = image['Id']
    assert protected() == receipt['protected'] and data_facts() == receipt['data'] and mounted() == receipt['mounted']
    save(P / 'prepared.json', {'state': 'BACKUP_IMAGES_READY_NOT_APPLIED', 'images': images, 'base': BASE,
        'commit': (P / 'commit.txt').read_text().strip(), 'backup': str(P / 'backup/receipt.json'),
        'env_delta': {'runtime': {'INTAKE_ENABLED': 'true'}, 'owner': {}}, 'data_writes': False,
        'old_assets_retained': True, 'rollback': 'Code/config rollback retains additive schema, approved grants/account and immutable audit; no destructive down migration or dump restore over new data.'})
    print((P / 'prepared.json').read_text())

def maintenance(mode, image):
    before = rc.inspect(rc.RUNTIME)
    config = copy.deepcopy(before['Config'])
    config.update(Image=image, Entrypoint=['python','/release/maintenance.py'], Cmd=[mode], OpenStdin=False,
        Healthcheck={'Test':['NONE']}, Labels={'release.expense.maintenance': SUFFIX})
    config['Env'] = [item for item in config['Env'] if not item.startswith('INTAKE_ENABLED=')] + ['INTAKE_ENABLED=true']
    host = copy.deepcopy(before['HostConfig'])
    host.update(RestartPolicy={'Name':'no','MaximumRetryCount':0}, PortBindings={}, PublishAllPorts=False)
    host['Binds'] = [*(host.get('Binds') or []), str(P / 'maintenance') + ':/release:ro']
    config['HostConfig'] = host
    config['NetworkingConfig'] = {'EndpointsConfig': {network: {} for network in before['NetworkSettings']['Networks']}}
    name = 'sketchbiz-expense-maintenance-' + mode + '-20261201'
    identifier = rc.api('POST','/containers/create?name=' + name,config)['Id']
    rc.api('POST','/containers/' + identifier + '/start', expected=(204,304))
    result = rc.api('POST','/containers/' + identifier + '/wait?condition=not-running')
    logs = subprocess.run(['docker','logs',identifier], capture_output=True)
    (V / ('maintenance-' + mode + '.log')).write_bytes(logs.stdout + logs.stderr)
    if result['StatusCode'] != 0:
        raise RuntimeError('Approved maintenance phase failed: ' + mode + '; private log retained, no automatic retry')
    response = json.loads(logs.stdout)
    save(P / (mode + '-receipt.json'), response)
    return response

def flag(env):
    return [item for item in env if not item.startswith('INTAKE_ENABLED=')] + ['INTAKE_ENABLED=true']

class ExpenseReplacement(Replacement):
    def expected_config(self):
        result = super().expected_config()
        if self.original_name == rc.RUNTIME:
            result['Env'] = flag(result['Env'])
        return result

def deploy():
    assert not (P / 'deployment.json').exists()
    core=Path('/home/behappyaiagent/codex-releases/sketchbiz-full-cycle-20261119')
    proof=json.loads((core/'issuer24-docker-lifecycle-results.json').read_text())
    assert proof['count']==14 and proof['shared_core_sha256']==filehash(core/'issuer24_lifecycle.py'), 'Existing lifecycle proof drift; no automatic retest'
    prepared = json.loads((P / 'prepared.json').read_text())
    receipt = json.loads((P / 'backup/receipt.json').read_text())
    manifest = verify_bundle()
    assert protected() == receipt['protected'] and data_facts() == receipt['data'] and mounted() == receipt['mounted']
    for role in BASE:
        assert rc.metadata(rc.inspect(rc.NAMES[role])) == receipt['targets'][role]
    for name, entry in receipt['files'].items():
        assert filehash(V / name) == entry['sha256']
    state = {'state': 'BACKUP_VERIFIED', 'commit': prepared['commit'], 'events': [], 'business_requests': False}
    def save_state():
        save(P / 'deployment.json', state)
    save_state()
    # No setup/financial command is sent through the customer APIs.
    activity = rc.idle('runtime')
    state['configuration_idle'] = activity
    assert activity['safe'], 'Activity gate held configuration; no bypass'
    for mode in ['migrate','roles','account']:
        state[mode] = maintenance(mode, prepared['images']['runtime'])
        state['state'] = mode.upper() + '_APPLIED'
        save_state()
        assert protected() == receipt['protected'] and data_facts() == receipt['data']
    completed = []
    try:
        for role in ['runtime','owner']:
            name, image = rc.NAMES[role], prepared['images'][role]
            before = rc.inspect(name)
            labels = before['Config']['Labels']
            paths = labels['com.docker.compose.project.config_files'].split(',')
            service = labels['com.docker.compose.service']
            active = Path(paths[-1]); old = active.read_bytes(); planned = json.loads(old)
            planned['services'][service]['image'] = image
            if role == 'runtime':
                planned['services'][service].setdefault('environment', {})['INTAKE_ENABLED'] = 'true'
            command = ['docker','compose','--project-directory',labels['com.docker.compose.project.working_dir'],'-p',labels['com.docker.compose.project']]
            for path in paths:
                command += ['-f',path]
            wanted = json.loads(rc.out(*command,'config','--format','json'))
            wanted['services'][service]['image'] = image
            delta = {'image':image}
            if role == 'runtime':
                delta['environment'] = {'INTAKE_ENABLED':'true'}
                wanted['services'][service].setdefault('environment', {})['INTAKE_ENABLED'] = 'true'
            override = V / (role + '-override.json')
            save(override, {'services': {service: delta}})
            assert json.loads(rc.out(*command,'-f',str(override),'config','--format','json')) == wanted
            config_hash = rc.out(*command,'-f',str(override),'config','--hash',service).decode().split()[-1]
            config = copy.deepcopy(before['Config']);config['Image'] = image
            config['Labels']['com.docker.compose.image'] = image;config['Labels']['com.docker.compose.config-hash'] = config_hash
            if role == 'runtime':config['Env'] = flag(config['Env'])
            config['HostConfig'] = copy.deepcopy(before['HostConfig']);config['HostConfig']['RestartPolicy'] = {'Name':'no','MaximumRetryCount':0}
            config['NetworkingConfig'] = {'EndpointsConfig': {key: {field:value[field] for field in ['IPAMConfig','Aliases','MacAddress'] if value.get(field) is not None} for key,value in before['NetworkSettings']['Networks'].items()}}
            stage = rc.api('POST','/containers/create?name=' + name + '-' + SUFFIX + '-stage',config)['Id']
            def health(baseline=False, role=role, before=before):
                ip = next(iter(before['NetworkSettings']['Networks'].values()))['IPAddress']
                url = 'http://' + ip + (':8000/health' if role=='runtime' else '/index.html')
                expected = rc.sha(rc.out('docker','exec',before['Id'],'cat','/usr/share/nginx/html/index.html')) if role=='owner' and baseline else filehash(P / 'owner/index.html') if role=='owner' else None
                for _ in range(100):
                    try:
                        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url,timeout=1) as response:
                            body = response.read();assert response.status==200
                            if role=='runtime':assert json.loads(body)['status']=='ok'
                            else:assert rc.sha(body)==expected
                            return
                    except Exception:time.sleep(.3)
                raise RuntimeError('Actual replacement health failed')
            def journal(event, data, role=role):
                state['events'].append({'role':role,'at':rc.at(),'event':event,**data});save_state()
            replacement = ExpenseReplacement(before,stage,name,name+'-before-'+SUFFIX,name+'-'+SUFFIX+'-failed',image,config_hash,health,journal)
            replacement.validate_stage()
            samples=[]
            for _ in range(8):
                samples.append(rc.idle(role))
                if len(samples)>=2 and samples[-1]['safe'] and samples[-2]['safe']:break
                time.sleep(.8)
            state[role+'_idle'] = samples
            if len(samples)<2 or not samples[-1]['safe'] or not samples[-2]['safe']:
                rc.api('DELETE','/containers/'+stage,expected=(204,));raise RuntimeError('Activity gate held before stop')
            def pin(data, active=active):
                temp=active.with_name(active.name+'.expense-tmp');temp.write_bytes(data);temp.chmod(active.stat().st_mode & 0o777);temp.replace(active)
            planned_bytes=(json.dumps(planned,indent=2)+'\n').encode()
            try:
                replacement.cutover(lambda: pin(planned_bytes))
                assert protected() == receipt['protected'] and data_facts() == receipt['data'] and mounted() == receipt['mounted']
                completed.append((replacement,lambda old=old,pin=pin:pin(old),lambda health=health:health(True)))
            except BaseException:
                replacement.health=lambda:health(True);replacement.rollback(lambda:pin(old));raise
        for name, entry in manifest['backend'].items():
            assert rc.sha(rc.out('docker','exec',rc.RUNTIME,'cat','/app/'+name)) == entry['after']
        for name, digest in manifest['owner'].items():
            assert rc.sha(rc.out('docker','exec',rc.WEB,'cat','/usr/share/nginx/html/'+name)) == digest
        state['activation'] = maintenance('verify',prepared['images']['runtime'])
        assert protected() == receipt['protected'] and data_facts() == receipt['data'] and mounted() == receipt['mounted']
        state.update(state='HEALTHY_DEPLOYED_AND_ACTIVATED',at=rc.at(),images=prepared['images'],
            financial_records_unchanged=True,loft_protected_unchanged=True,original105_outcomes_unchanged=True,
            uat_deployed=False,old_tests_rerun=False,rollback_containers_retained=True,normal_login_required_after_role_change=True)
        save_state();print(json.dumps({key:value for key,value in state.items() if key not in ['events','runtime_idle','owner_idle']}))
    except BaseException:
        for replacement, restore, baseline_health in reversed(completed):
            replacement.health=baseline_health;replacement.rollback(restore)
        state['state']='CODE_ROLLED_BACK_CONFIGURATION_AND_AUDIT_RETAINED';save_state();raise

if __name__ == '__main__':
    with rc.LOCK.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        {'prepare':prepare,'deploy':deploy}[sys.argv[1]]()
