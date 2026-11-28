from pathlib import Path
import hashlib,json,shutil,tarfile
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
records=[]
for name,actual in [('replay_resources','/private/tmp/responsivegpt_w5_replay_resources_v1_20261107'),('state_resources','/private/tmp/responsivegpt_w5_state_resources_v2_20261107')]:
 source=Path(actual);target=HERE/name
 result=json.loads((source/'result.json').read_text());assert result['result']=='PASS'
 shutil.copytree(source,target)
 files={str(p.relative_to(source)):sha(p) for p in source.rglob('*') if p.is_file()}
 assert files=={str(p.relative_to(target)):sha(p) for p in target.rglob('*') if p.is_file()}
 records.append({'actual_root':str(source),'retained_root':str(target.relative_to(ROOT)),'result':'BYTE_IDENTICAL','files':files})
source=Path('/private/tmp/responsivegpt_w5_state_resources_v1_20261107');target=HERE/'state_intermediate_v1';target.mkdir()
files={str(p.relative_to(source)):sha(p) for p in source.rglob('*') if p.is_file()}
archive=target/'raw-evidence.tar.gz'
with tarfile.open(archive,'w:gz',compresslevel=1) as tar:
 for name in sorted(files):tar.add(source/name,arcname=name,recursive=False)
verified={}
with tarfile.open(archive) as tar:
 for member in tar:
  f=tar.extractfile(member);verified[member.name]=hashlib.sha256(f.read()).hexdigest()
assert verified==files
(target/'archive-members.json').write_text(json.dumps({'result':'PASS','members':files,'archive_sha256':sha(archive),'scope':'Intermediate v1 typed resources only; not relabeled as final source. Final resources rerun after W5-only protocol/timeout changes.'},indent=2)+'\n')
shutil.copyfile(source/'result.json',target/'result.json');shutil.copyfile(source/'source-identity.json',target/'source-identity.json')
(HERE/'relocation-verification.json').write_text(json.dumps({'result':'PASS','relocations':records,'intermediate_archive':{'actual_root':str(source),'members':len(files),'sha256':sha(archive)},'embedded_absolute_paths':'Original execution paths preserved; resolve relative suffix under retained_root.'},indent=2)+'\n')
print({'retained_batches':2,'files':sum(len(r['files']) for r in records),'intermediate_members':len(files)})
