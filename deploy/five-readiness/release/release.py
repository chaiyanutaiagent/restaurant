"""Code-only Sketchbiz five-fixes release; reused replacement/rollback lifecycle.
Prepared locally only; no migration, configuration, rights, accounts or business writes.
"""
import copy,fcntl,hashlib,json,os,subprocess,sys,time,urllib.request
from pathlib import Path
os.umask(0o077)
sys.path.insert(0,'/home/behappyaiagent/codex-releases/sketchbiz-d01-dual-use-20261125')
import release_common as rc
from issuer24_lifecycle import Replacement
P=Path(__file__).resolve().parent;V=P/'private';SUFFIX='five-fixes-20261203'
BASE={'runtime':'sha256:fd80357db775a50cf39564b718c39b32b3b588cda47f25212cfd5e4bfebbca78',
      'owner':'sha256:6c4dde72145abfd1b4e7572535d71335980aa1897ca6376198296d2e1d15ed66'}
G='foodchain-retail-prod-gateway-1';OP='/usr/share/nginx/html/operator-workspaces/sketchbiz'
def save(path,value):path.write_text(json.dumps(value,indent=2,default=str)+'\n')
def sha(path):
    with path.open('rb') as file:return hashlib.file_digest(file,'sha256').hexdigest()
def protected():
    names=['restaurant-pos-prod-backend-1','restaurant-pos-prod-frontend-1','restaurant-pos-prod-nginx-1',
           'restaurant-pos-prod-postgres-1','foodchain-retail-prod-backend-1',G,'foodchain-retail-prod-postgres-1']
    result={name:rc.metadata(rc.inspect(name)) for name in names}
    for container,path in [(G,'/etc/nginx'),(G,'/usr/share/nginx/html/operator-workspaces/theloft'),(G,'/usr/share/nginx/html/index.html'),('restaurant-pos-prod-nginx-1','/etc/nginx')]:
        result[container+path]=rc.sha(rc.out('docker','cp',container+':'+path,'-'))
    return result
def mounted():
    return {role:{m['Destination']:rc.sha(rc.out('docker','exec',name,'cat',m['Destination'])) for m in rc.inspect(name)['Mounts'] if m['Destination'].startswith(('/run/config/','/run/secrets/'))} for role,name in rc.NAMES.items()}
def facts():
    # Read-only deployment fingerprints, not a replay of historical business tests.
    return rc.python(rc.RUNTIME,'''import asyncio,json
from sqlalchemy import text
from app.database import AsyncSessionLocal,PlatformSessionLocal,TakeawaySessionLocal
async def rows(db,table,required):
 present=await db.scalar(text("SELECT to_regclass(:table) IS NOT NULL"),{'table':'public.'+table})
 assert present or not required,'Required protected table missing: '+table
 assert not present or required,'Expected absent baseline table changed: '+table
 if not present:return {'present':False}
 result=dict((await db.execute(text("SELECT count(*) rows,md5(coalesce(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text)),'')) digest FROM "+table+" t"))).mappings().one())
 return {'present':True,**result}
async def main():
 result={}
 for label,factory,database,role,tables in [
  ('erp',AsyncSessionLocal,'sketchbiz_erp_db','fcs_sketchbiz_ops',[
   'sale_orders','sale_order_items','payments','cashier_shifts','pos_cash_movements','stock_movements','stock_balances',
   'journal_entries','journal_lines','accounts','account_balances','supplier_invoices','ap_payments','ap_payment_allocations','wht_certificates','tax_ledger_entries',
   'sketchbiz_product_commands_v1','business_shop_operation_outcomes_v1','sketchbiz_product_receipt_snapshots_v1',
   'sketchbiz_product_settings_v1','sketchbiz_product_audit_v1','sketchbiz_product_refund_facts_v1','sketchbiz_product_provider_events_v1','approval_grant_usages',
   'leave_balances','leave_types','leave_requests','employees','employee_salaries','attendance_records','work_schedules','payroll_runs','payroll_items','payroll_item_lines','salary_components',
   'business_capability_policies_v1','business_capability_workspaces_v1','hr_recruitment_jobs','hr_recruitment_applications',
   'refund_quotes','refund_operations','refund_operation_items','refund_payment_legs','refund_tax_links','refund_operation_audits',
   'recipes','recipe_ingredients','recipe_reviews','recipe_legacy_registrations','recipe_production_runs',
   'products','units','company_kitchens','company_ingredients','company_ingredient_aliases','company_ingredient_lots','brands','brand_branches','stock_locations']),
  ('takeaway',TakeawaySessionLocal,'sketchbiz_takeaway_db','fcs_sketchbiz_ops',[
   'takeaway_orders','takeaway_order_items','takeaway_payments','takeaway_receipts','takeaway_shifts','takeaway_cash_movements',
   'takeaway_operational_outbox','takeaway_stock_movements','takeaway_stock_balances','takeaway_recipes','takeaway_recipe_ingredients',
   'takeaway_catalog_items','takeaway_units','sketchbiz_product_commands_v1','sketchbiz_product_receipt_snapshots_v1']),
  ('canonical',PlatformSessionLocal,'restaurant_platform_core_db','foodchain_retail',[
   'roles','role_permissions','staff_role_assignments','user_branches','platform_tenant_profiles','permissions','approval_grant_usages'])]:
  async with factory() as db:
   await db.execute(text('SET TRANSACTION READ ONLY'))
   await db.execute(text("SET LOCAL statement_timeout='30s'"))
   assert tuple((await db.execute(text('SELECT (SELECT system_identifier::text FROM pg_control_system()),current_database(),current_user'))).one())==('7700809504367194146',database,role)
   if label=='erp':
    assert (await db.execute(text('SELECT version_num FROM alembic_version'))).scalars().all()==['sbhr0037']
    result['erp:schema']='sbhr0037'
   # Exact fresh qualified catalog: only these two unrelated tables are absent.
   # Preserve that absence; do not create them or downgrade D01 protection.
   absent={('takeaway','takeaway_cash_movements'),('canonical','approval_grant_usages')}
   for table in tables:result[label+':'+table]=await rows(db,table,(label,table) not in absent)
   if label in ('canonical','erp'):
    # Account-state fingerprints contain no credential/contact values.
    result[label+':account_state']=dict((await db.execute(text("SELECT count(*) rows,md5(coalesce(string_agg(md5(row(id,company_id,is_active,is_superuser,credential_version,deleted_at)::text),'' ORDER BY id),'')) digest FROM users"))).mappings().one())
   if label=='canonical':
    result['canonical:invitation_state']=dict((await db.execute(text("SELECT count(*) rows,md5(coalesce(string_agg(md5(row(id,company_id,branch_id,role_id,used_at,revoked_at,created_user_id)::text),'' ORDER BY id),'')) digest FROM user_invitations"))).mappings().one())

   await db.rollback()
 print(json.dumps(result))
asyncio.run(main())
''')
def bundle():
    helpers=json.loads((P/'release-source-hashes.json').read_text())
    for name,digest in helpers.items():assert sha(P/name)==digest,name
    manifest=json.loads((P/'manifest.json').read_text())
    assert manifest['base']==BASE and not manifest['new_permissions'] and manifest['no_business_data_seed']
    assert manifest['new_migration'] is None and not manifest['configuration_changes'] and bool(manifest.get('operator'))
    assert manifest['schema']=='sbhr0037'
    assert set(manifest['backend'])=={'app/services/hr_service.py','app/services/recipe_service.py','app/services/customer_entry.py','app/sketchbiz_product/recipes.py','app/platform_workspace/entries/sketchbiz-dedicated-prod-v1.html'}
    for name,item in manifest['backend'].items():assert sha(P/'runtime'/name)==item['after'],name
    for side in ('owner','operator'):
        for name,digest in manifest[side].items():assert sha(P/side/name)==digest,name
    assert sha(P/'owner/sw.js')=='76c6ab24236a4f5681b588770e04231e71fa96d224570aaf06adce9032914657'
    for side,expected in [('runtime',manifest['backend']),('owner',manifest['owner']),('operator',manifest['operator'])]:
        assert {str(p.relative_to(P/side)) for p in (P/side).rglob('*') if p.is_file()}==set(expected),side+' unexpected payload files'
        assert not any(p.is_symlink() for p in (P/side).rglob('*')),side+' symlinks not allowed'
    return manifest
def build_images(manifest):
    # Tar extraction under the private release umask must not make public code
    # unreadable to the original non-root runtime/nginx users. Only these two
    # code/static trees are normalized; private backups and secrets stay private.
    for side in ('runtime','owner','operator'):
        root=P/side;root.chmod(0o755)
        for file in root.rglob('*'):
            assert not file.is_symlink()
            file.chmod(0o755 if file.is_dir() else 0o644)
    images={}
    for role in BASE:
        base_tag='fcs-five-fixes-'+role+'-base:20261203';tag='fcs-five-fixes-'+role+':20261203'
        rc.out('docker','tag',BASE[role],base_tag)
        dockerfile=P/(role+'.Dockerfile');dockerfile.write_text('FROM '+base_tag+'\nCOPY . '+('/app/' if role=='runtime' else '/usr/share/nginx/html/')+'\n')
        build=subprocess.run(['docker','build','--network=none','--pull=false','-f',str(dockerfile),'-t',tag,str(P/role)],capture_output=True)
        (V/(role+'-build.log')).write_bytes(build.stdout+build.stderr);assert build.returncode==0
        image=json.loads(rc.out('docker','image','inspect',tag))[0];base=json.loads(rc.out('docker','image','inspect',BASE[role]))[0]
        assert image['Config']==base['Config'] and image['RootFS']['Layers'][:len(base['RootFS']['Layers'])]==base['RootFS']['Layers']
        images[role]=image['Id']
    source_check='import hashlib,json,pathlib,sys; m=json.loads(sys.argv[1]); [pathlib.Path(p).read_bytes() for p in ("/app/app/config.py","/app/app/database.py")]; assert all(hashlib.sha256(pathlib.Path("/app/"+p).read_bytes()).hexdigest()==v["after"] for p,v in m.items()); print("DEFAULT_RUNTIME_USER_CODE_READABLE")'
    assert b'DEFAULT_RUNTIME_USER_CODE_READABLE' in rc.out('docker','run','--rm','--network','none','--entrypoint','python',images['runtime'],'-c',source_check,json.dumps(manifest['backend']))
    rc.out('docker','run','--rm','--network','none','--user','65534:65534','--entrypoint','sh',images['owner'],'-c','for file do test -r "$file" || exit 1; done','read-check',*['/usr/share/nginx/html/'+name for name in manifest['owner']])
    return images
def operator_files():
    lines=rc.out('docker','exec',G,'sh','-c','find '+OP+' -type f -exec sha256sum {} +').decode().splitlines()
    result={}
    for line in lines:
        digest,name=line.split(None,1);assert name.startswith(OP+'/');result[name[len(OP)+1:]]=digest
    return result
def operator_expected(receipt,manifest,new_index):
    expected=dict(receipt['operator_files'])
    for name,digest in manifest['operator'].items():
        if name=='index.html':
            if new_index:expected[name]=digest
        else:
            assert name.startswith('assets/') and ('..' not in name.split('/'))
            assert name not in expected or expected[name]==digest,'Operator asset collision'
            expected[name]=digest
    assert operator_files()==expected,'Unapproved operator file changed'
def swap_index(file,label):
    tmp=OP+'/index.'+label+'.tmp';rc.out('docker','cp',str(file),G+':'+tmp);rc.out('docker','exec',G,'chmod','644',tmp);rc.out('docker','exec',G,'mv',tmp,OP+'/index.html')
def prepare():
    assert not V.exists();V.mkdir()
    manifest=bundle()
    receipt={'at':rc.at(),'protected':protected(),'facts':facts(),'mounted':mounted(),'targets':{},'operator_files':operator_files()}
    assert receipt['operator_files']['index.html']==manifest['operator_index_before']
    (V/'operator-files.tar').write_bytes(rc.out('docker','cp',G+':'+OP,'-'))
    (V/'operator-index.html').write_bytes(rc.out('docker','exec',G,'cat',OP+'/index.html'))
    save(P/'preflight-receipt.json',receipt)
    for role,name in rc.NAMES.items():
        before=rc.inspect(name);assert before['Image']==BASE[role]
        save(V/(role+'-container.json'),before);receipt['targets'][role]=rc.metadata(before)
        for source in before['Config']['Labels']['com.docker.compose.project.config_files'].split(','):
            (V/(role+'-compose-'+hashlib.sha256(source.encode()).hexdigest()[:12])).write_bytes(Path(source).read_bytes())
        with (V/(role+'-image.tar')).open('wb') as out:subprocess.run(['docker','image','save',BASE[role]],stdout=out,stderr=subprocess.PIPE,check=True)
    for name,item in manifest['backend'].items():
        if item['before'] is None:rc.out('docker','exec',rc.RUNTIME,'test','!','-e','/app/'+name)
        else:assert rc.sha(rc.out('docker','exec',rc.RUNTIME,'cat','/app/'+name))==item['before'],name
    for role,container,path in [('runtime',rc.RUNTIME,'/app/app'),('owner',rc.WEB,'/usr/share/nginx/html')]:
        (V/(role+'-files.tar')).write_bytes(rc.out('docker','cp',container+':'+path,'-'))
    holders=[]
    for pg in ('restaurant-pos-prod-postgres-1','foodchain-retail-prod-postgres-1'):
        result=subprocess.run(['docker','exec',pg,'sh','-c','psql -X -U "$POSTGRES_USER" -d postgres -Atc "SELECT system_identifier FROM pg_control_system()"'],capture_output=True,text=True)
        if result.returncode==0 and result.stdout.strip()=='7700809504367194146':holders.append(pg)
    assert len(holders)==1,'Exact PostgreSQL authority required'
    for database in ('sketchbiz_erp_db','sketchbiz_takeaway_db','restaurant_platform_core_db'):
        file=V/(database+'.dump')
        with file.open('wb') as out:subprocess.run(['docker','exec',holders[0],'sh','-c','exec pg_dump -U "$POSTGRES_USER" -Fc '+database],stdout=out,stderr=subprocess.PIPE,check=True)
        with file.open('rb') as source:catalog=subprocess.run(['docker','exec','-i',holders[0],'pg_restore','--list'],stdin=source,capture_output=True,check=True).stdout
        if database!='sketchbiz_takeaway_db':assert b'TABLE DATA public companies' in catalog
        required={'sketchbiz_erp_db':b'TABLE DATA public journal_entries','sketchbiz_takeaway_db':b'TABLE DATA public takeaway_orders','restaurant_platform_core_db':b'TABLE DATA public role_permissions'}[database]
        assert required in catalog
    receipt['files']={p.name:{'bytes':p.stat().st_size,'sha256':sha(p)} for p in V.iterdir() if p.is_file()}
    save(P/'backup-receipt.json',receipt)
    images=build_images(manifest)
    assert protected()==receipt['protected'] and mounted()==receipt['mounted'] and facts()==receipt['facts']
    save(P/'prepared.json',{'state':'BACKUP_IMAGES_READY_NOT_APPLIED','images':images,'base':BASE,'data_writes':False,'env_changes':False,'old_assets_retained':True})
    print((P/'prepared.json').read_text())
def deploy():
    assert not (P/'deployment.json').exists()
    manifest=bundle();prepared=json.loads((P/'prepared.json').read_text());receipt=json.loads((P/'backup-receipt.json').read_text())
    core=Path('/home/behappyaiagent/codex-releases/sketchbiz-full-cycle-20261119');proof=json.loads((core/'issuer24-docker-lifecycle-results.json').read_text())
    assert proof['count']==14 and proof['shared_core_sha256']==sha(core/'issuer24_lifecycle.py'),'Existing lifecycle proof drift'
    assert protected()==receipt['protected'] and facts()==receipt['facts'] and mounted()==receipt['mounted']
    for role,name in rc.NAMES.items():assert rc.metadata(rc.inspect(name))==receipt['targets'][role]
    for name,item in receipt['files'].items():assert sha(V/name)==item['sha256']
    state={'state':'BACKUP_VERIFIED','events':[],'business_requests':False,'uat_deployed':False,'old_tests_rerun':False};completed=[];swapped=False
    def record():save(P/'deployment.json',state)
    record()
    assert operator_files()==receipt['operator_files']
    # Existing recruitment delivery: old content-addressed assets retained.
    for name,digest in manifest['operator'].items():
        if name=='index.html':continue
        target=OP+'/'+name;existing=subprocess.run(['docker','exec',G,'sha256sum',target],capture_output=True,text=True)
        if existing.returncode==0:assert existing.stdout.split()[0]==digest
        else:rc.out('docker','cp',str(P/'operator'/name),G+':'+target);rc.out('docker','exec',G,'chmod','644',target)
    operator_expected(receipt,manifest,False)
    try:
        for role in ('runtime','owner'):
            name=rc.NAMES[role];before=rc.inspect(name);assert before['Image']==BASE[role]
            image=prepared['images'][role];labels=before['Config']['Labels'];paths=labels['com.docker.compose.project.config_files'].split(',')
            service=labels['com.docker.compose.service'];active=Path(paths[-1]);old=active.read_bytes();planned=json.loads(old);planned['services'][service]['image']=image
            command=['docker','compose','--project-directory',labels['com.docker.compose.project.working_dir'],'-p',labels['com.docker.compose.project']]
            for path in paths:command+=['-f',path]
            wanted=json.loads(rc.out(*command,'config','--format','json'));wanted['services'][service]['image']=image
            override=V/(role+'-override.json');save(override,{'services':{service:{'image':image}}})
            assert json.loads(rc.out(*command,'-f',str(override),'config','--format','json'))==wanted
            config_hash=rc.out(*command,'-f',str(override),'config','--hash',service).decode().split()[-1]
            config=copy.deepcopy(before['Config']);config['Image']=image;config['Labels']['com.docker.compose.image']=image;config['Labels']['com.docker.compose.config-hash']=config_hash
            config['HostConfig']=copy.deepcopy(before['HostConfig']);config['HostConfig']['RestartPolicy']={'Name':'no','MaximumRetryCount':0}
            config['NetworkingConfig']={'EndpointsConfig':{key:{f:v[f] for f in ('IPAMConfig','Aliases','MacAddress') if v.get(f) is not None} for key,v in before['NetworkSettings']['Networks'].items()}}
            stage=rc.api('POST','/containers/create?name='+name+'-'+SUFFIX+'-stage',config)['Id']
            def health(baseline=False,role=role,before=before):
                ip=next(iter(before['NetworkSettings']['Networks'].values()))['IPAddress']
                target='http://'+ip+(':8000/health' if role=='runtime' else '/index.html')
                expected=rc.sha(rc.out('docker','exec',before['Id'],'cat','/usr/share/nginx/html/index.html')) if role=='owner' and baseline else sha(P/'owner/index.html') if role=='owner' else None
                for _ in range(100):
                    try:
                        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(target,timeout=1) as response:
                            body=response.read();assert response.status==200
                            if role=='runtime':assert json.loads(body)['status']=='ok'
                            else:assert rc.sha(body)==expected
                            return
                    except Exception:time.sleep(.25)
                raise RuntimeError('Replacement health failed')
            def journal(event,data,role=role):state['events'].append({'role':role,'event':event,**data});record()
            replacement=Replacement(before,stage,name,name+'-before-'+SUFFIX,name+'-'+SUFFIX+'-failed',image,config_hash,health,journal)
            replacement.validate_stage();samples=[]
            for _ in range(8):
                samples.append(rc.idle(role))
                if len(samples)>=2 and samples[-1]['safe'] and samples[-2]['safe']:break
                time.sleep(.8)
            state[role+'_idle']=samples;record()
            if len(samples)<2 or not samples[-1]['safe'] or not samples[-2]['safe']:
                rc.api('DELETE','/containers/'+stage,expected=(204,));raise RuntimeError('Activity gate held before stop')
            def pin(data,active=active):
                temp=active.with_name(active.name+'.five-fixes-tmp');temp.write_bytes(data);temp.chmod(active.stat().st_mode&0o777);temp.replace(active)
            try:replacement.cutover(lambda pin=pin,planned=planned:pin((json.dumps(planned,indent=2)+'\n').encode()))
            except BaseException:
                replacement.health=lambda health=health:health(True);replacement.rollback(lambda pin=pin,old=old:pin(old));raise
            completed.append((replacement,lambda pin=pin,old=old:pin(old),lambda health=health:health(True)))
            assert protected()==receipt['protected'] and facts()==receipt['facts'] and mounted()==receipt['mounted']
        swap_index(P/'operator/index.html',SUFFIX);swapped=True
        operator_expected(receipt,manifest,True)
        for name,item in manifest['backend'].items():assert rc.sha(rc.out('docker','exec',rc.RUNTIME,'cat','/app/'+name))==item['after'],name
        for side,container,root in [('owner',rc.WEB,'/usr/share/nginx/html'),('operator',G,OP)]:
            for name,digest in manifest[side].items():assert rc.sha(rc.out('docker','exec',container,'cat',root+'/'+name))==digest,name
        state['schema']='sbhr0037' # Exact read-only schema fingerprint is asserted below.
        assert protected()==receipt['protected'] and facts()==receipt['facts'] and mounted()==receipt['mounted']
        state.update(state='HEALTHY_DEPLOYED',at=rc.at(),images=prepared['images'],financial_and_HR_records_unchanged=True,refund_recipe_recruitment_records_unchanged=True,permissions_unchanged=True,loft_unchanged=True,operator_old_assets_retained=True,operator_index_swapped=True,schema_unchanged=True,configuration_changes=False,rollback_containers_retained=True)
        record();print(json.dumps({k:v for k,v in state.items() if k not in ('events','runtime_idle','owner_idle')}))
    except BaseException as exc:
        state['failure']=repr(exc)
        if swapped:swap_index(V/'operator-index.html','rollback-'+SUFFIX)
        for replacement,restore,old_health in reversed(completed):replacement.health=old_health;replacement.rollback(restore)
        state['state']='HELD_OR_ROLLED_BACK';record();raise
if __name__=='__main__':
    with rc.LOCK.open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        {'prepare':prepare,'deploy':deploy}[sys.argv[1]]()
