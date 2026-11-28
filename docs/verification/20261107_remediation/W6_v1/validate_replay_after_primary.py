"""Revalidate shared legacy CLI dependencies after the four primary runs finish."""
from pathlib import Path
import hashlib,json,os,subprocess,sys,time
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
primary=Path('/private/tmp/responsivegpt_w6_execution_resources_v3_20261108')
while not (primary/'result.json').exists():
    if (primary/'failure.json').exists():raise RuntimeError('Primary resource validation failed; preserve it before further acceptance')
    time.sleep(.5)
assert json.loads((primary/'result.json').read_text())['result']=='PASS'
code=json.loads((HERE/'final_v4/result.json').read_text())['source_sha256']
for name,want in code.items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==want,name
command=[sys.executable,'scripts/validate_runner_resources.py','--output-dir','/private/tmp/responsivegpt_w6_replay_resources_v1_20261108']
(HERE/'replay-invocation.json').write_text(json.dumps({'command':command,'primary_must_finish_before_start':str(primary/'result.json'),'started_at_epoch_s':time.time(),'source_files':len(code)},indent=2)+'\n')
with (HERE/'replay-resource-v1.stdout.log').open('w') as out:
    result=subprocess.run(command,cwd=ROOT,stdout=out,stderr=subprocess.STDOUT,
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(ROOT/'src')})
(HERE/'replay-exit.json').write_text(json.dumps({'command':command,'exit_code':result.returncode,'finished_at_epoch_s':time.time()},indent=2)+'\n')
raise SystemExit(result.returncode)
