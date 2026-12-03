"""Package exact tested sources/build output; preserve prior assets and SW behavior."""
import ast,hashlib,json,re,shutil
from pathlib import Path
P=Path(__file__).resolve().parent;ROOT=P.parent.parent;C=P.parent/'sketchbiz-five-readiness-fixes-20261202';R=P/'release';U=P/'public-release'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def copy(src,dst):
 assert src.is_file() and not src.is_symlink();dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst);dst.chmod(0o644)
def save(p,v):p.write_text(json.dumps(v,indent=2)+'\n')
proof=json.loads((C/'source-manifest.json').read_text());build=json.loads((P/'build-complete/result.json').read_text());assert build['status']=='PASS_DELIVERY_BUILDS'
manifest={'base':{'runtime':'sha256:fd80357db775a50cf39564b718c39b32b3b588cda47f25212cfd5e4bfebbca78','owner':'sha256:6c4dde72145abfd1b4e7572535d71335980aa1897ca6376198296d2e1d15ed66'},'schema':'sbhr0037','backend':{},'owner':{},'operator':{},'new_permissions':[],'new_migration':None,'configuration_changes':[],'no_business_data_seed':True,'old_tests_rerun':False}
for row in proof['files']:
 source=ROOT/row['source'];candidate=ROOT/row['candidate'];assert sha(source)==row['hashes'][0].split()[0] and sha(candidate)==row['hashes'][1].split()[0]
 if '/backend/' in row['candidate']:
  rel='app/'+row['candidate'].split('/backend/app/',1)[1];copy(candidate,R/'runtime'/rel);manifest['backend'][rel]={'before':sha(source),'after':sha(candidate)}
for side in ('owner','operator','public'):
 root=P/'assembled-complete'/side
 for name,digest in build['targets'][side]['sources'].items():assert sha(root/name)==digest
 for f in (root/'dist-release').rglob('*'):
  if not f.is_file() or f.name.startswith('._'):continue
  rel=str(f.relative_to(root/'dist-release'))
  if side=='public':
   if rel=='sw.js' or rel.startswith('workbox-'):continue
   copy(f,U/'bundle/html'/rel)
  else:
   if side=='operator' and rel!='index.html' and not rel.startswith('assets/'):continue
   assert rel!='sw.js';copy(f,R/side/rel);manifest[side][rel]=sha(f)
worker=P.parent/'sketchbiz-station-kitchen-20261202/release/owner/sw.js';assert sha(worker)=='76c6ab24236a4f5681b588770e04231e71fa96d224570aaf06adce9032914657'
copy(worker,R/'owner/sw.js');manifest['owner']['sw.js']=sha(worker)
old_entry=P.parent/'sketchbiz-account-management-20261202/release/operator/index.html';assert sha(old_entry)=='cea6e024eaa1b9b23a49bcfd787a0dc68356c87e55e5519902a10bf42c54385b'
entry='app/platform_workspace/entries/sketchbiz-dedicated-prod-v1.html';copy(R/'operator/index.html',R/'runtime'/entry);manifest['backend'][entry]={'before':sha(old_entry),'after':sha(R/'runtime'/entry)};manifest['operator_index_before']=sha(old_entry)
save(R/'manifest.json',manifest);ast.parse((R/'release.py').read_text());save(R/'release-source-hashes.json',{f:sha(R/f) for f in ('release.py','manifest.json')})
# Existing public worker and host-specific routing are retained byte-for-byte
# except its precache data. Marketing/static baseline is kept in the base image.
B=P.parent/'public-marketing-release-20261201/upload/bundle'
sw=B/'html/sw.js';nginx=B/'default.conf'
assert sha(sw)=='07d4c8769966b1002b67885a28f3aa43786bb70f28771d074ed7dd8b6912520a'
assert sha(nginx)=='2f98701834ad4dff7e43ed98b22b47e6e7aa90ed217146c4818039bd8a8f904c'
source=sw.read_text();match=re.search(r'e\.precacheAndRoute\((\[.*?\]),\{\}\)',source);assert match
entries=dict(re.findall(r'\{url:"([^"]+)",revision:("[^"]+"|null)\}',match[1]));assert entries
for f in (U/'bundle/html').rglob('*'):
 if f.is_file():
  rel=str(f.relative_to(U/'bundle/html'));entries[rel]='null' if rel.startswith('assets/') else json.dumps(hashlib.md5(f.read_bytes()).hexdigest())
literal='['+','.join('{url:'+json.dumps(k)+',revision:'+v+'}' for k,v in entries.items())+']'
updated=source[:match.start(1)]+literal+source[match.end(1):]
(U/'bundle/html/sw.js').write_text(updated);copy(nginx,U/'bundle/default.conf')
assert re.sub(r'e\.precacheAndRoute\((\[.*?\]),\{\}\)','PRECACHE',updated)==re.sub(r'e\.precacheAndRoute\((\[.*?\]),\{\}\)','PRECACHE',source)
save(U/'bundle/overlay-manifest.json',{'base_image':'sha256:c796618f12607afb79af06ddf64fc3eec019e3221fa1d1166244fbc05798b71d','base_sw':sha(sw),'base_nginx':sha(nginx),'files':{str(f.relative_to(U/'bundle')):sha(f) for f in sorted((U/'bundle').rglob('*')) if f.is_file()}})
for folder in (R/'runtime',R/'owner',R/'operator',U/'bundle'):
 for f in [folder,*folder.rglob('*')]:f.chmod(0o755 if f.is_dir() else 0o644)
ast.parse((U/'release.py').read_text())
save(P/'package-receipt.json',{'status':'PACKAGED_NOT_DEPLOYED','tested_source_manifest_sha256':sha(C/'source-manifest.json'),'sketchbiz_manifest_sha256':sha(R/'manifest.json'),'public_manifest_sha256':sha(U/'bundle/overlay-manifest.json'),'new_business_tests':0,'application_source_changes_after_tests':0,'generated_runtime_entry_matches_operator_index':True,'worker_algorithm_unchanged':True,'nginx_unchanged':True})
print('PACKAGED exact tested source + compiled assets; no tests or server action')
