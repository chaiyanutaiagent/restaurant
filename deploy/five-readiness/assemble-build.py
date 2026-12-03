"""Compose exact previously checked deltas and build delivery assets once. No tests."""
import hashlib,json,os,shutil,subprocess,time
from pathlib import Path
P=Path(__file__).resolve().parent;C=P.parent/'sketchbiz-five-readiness-fixes-20261202';ROOT=P.parent.parent
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
manifest=json.loads((C/'source-manifest.json').read_text())
assert json.loads((C/'evidence-first/backend-result.json').read_text())['status']=='PASS'
assert json.loads((C/'frontend-evidence/result.json').read_text())['status']=='PASS'
for row in manifest['files']:
 for key,h in zip(('source','candidate'),row['hashes']):assert sha(ROOT/row[key])==h.split()[0],row[key]
E=P/'build-complete';E.mkdir(exist_ok=False);A=P/'assembled-complete';A.mkdir(exist_ok=False)
bases={'owner':P.parent/'sketchbiz-station-kitchen-20261202/assembled/frontend','operator':P.parent/'sketchbiz-account-management-20261202/assembled/operator','public':P.parent/'public-marketing-release-20261201/frontend'}
result={'old_tests_rerun':False,'typecheck_repeated':False,'targets':{}}
for side,base in bases.items():
 target=A/side
 def ignore(folder,names):return [n for n in names if n.startswith(('._','.env')) or n in ('node_modules','.git','__pycache__') or (Path(folder)==base and (n=='dist' or n.startswith('dist-')))]
 shutil.copytree(base,target,ignore=ignore)
 (target/'node_modules').symlink_to(ROOT/'frontend/node_modules')
 before={str(f.relative_to(target)):sha(f) for f in (target/'src').rglob('*') if f.is_file()}
 for f in (C/side/'src').rglob('*'):
  if f.is_file():shutil.copyfile(f,target/'src'/f.relative_to(C/side/'src'))
 after={str(f.relative_to(target)):sha(f) for f in (target/'src').rglob('*') if f.is_file()}
 delta={k:{'before':before[k],'after':v} for k,v in after.items() if v!=before[k]}
 assert set(delta)=={str(f.relative_to(C/side)) for f in (C/side/'src').rglob('*') if f.is_file()}
 env={k:v for k,v in os.environ.items() if not k.startswith('VITE_') and k!='CI_DISABLE_PWA'}
 url='/'
 if side!='public':
  url='/sketchbiz/' if side=='owner' else '/operator-workspaces/sketchbiz/'
  env.update(CI_DISABLE_PWA='true',VITE_UNIFIED_SHOP_UI='true',VITE_SKETCHBIZ_PRODUCT_CANDIDATE='true',VITE_API_BASE_URL='/api/sketchbiz' if side=='owner' else '/api/operator-workspace/targets/sketchbiz')
  if side=='operator':env['VITE_PLATFORM_WORKSPACE_RUNTIME']='sketchbiz-dedicated-prod-v1'
 command=['npm','run','build','--','--base='+url,'--outDir=dist-release'];start=time.monotonic()
 with (E/(side+'.log')).open('w') as out:code=subprocess.run(command,cwd=target,env=env,stdout=out,stderr=subprocess.STDOUT).returncode
 result['targets'][side]={'exit_code':code,'seconds':round(time.monotonic()-start,2),'delta':delta,'sources':after}
 (E/'result.json').write_text(json.dumps(result,indent=2))
 assert code==0,side+' build failed; do not rerun completed builds'
 print('BUILT '+side,flush=True)
result['status']='PASS_DELIVERY_BUILDS';result['prior_preparation_failure']='build/owner.log: distribution source omitted by overly broad assembly ignore, corrected without application edits';(E/'result.json').write_text(json.dumps(result,indent=2))
