"""Execute exactly the two authorized slots, stop on failure, retain raw costs."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess,sys,time
import psutil
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[2]
parser=argparse.ArgumentParser();parser.add_argument('--experiment-dir',type=Path,default=BASE)
HERE=parser.parse_args().experiment_dir.resolve()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
gate=subprocess.run([sys.executable,'scripts/check_route_acceptance.py','--before','G5'],cwd=ROOT,capture_output=True,text=True)
save(HERE/'paid-entry-gate.json',{'command':['scripts/check_route_acceptance.py','--before','G5'],'exit_code':gate.returncode,'output':json.loads(gate.stdout)})
assert gate.returncode==0,'G4 prerequisites must pass before any paid inference'
freeze=json.loads((HERE/'cloud-source-freeze.json').read_text())
for name,want in freeze.items():assert sha(ROOT/name)==want,name
manifest=HERE/'pilot-public-manifest.json';plan=json.loads(manifest.read_text());results=[]
assert len(plan['runs'])<=2 and sum(v['config']['run_limits']['max_attempts'] for v in plan['runs'].values())<=plan['aggregate_max_attempts']<=420
assert sum(v['config']['run_limits']['max_tokens'] for v in plan['runs'].values())<=plan['aggregate_max_tokens']<=1000000
for slot,spec in plan['runs'].items():
    run=HERE/'runs'/slot
    if run.exists():raise FileExistsError('Do not rerun or resume a paid slot automatically: '+slot)
    command=[sys.executable,'-m','responsivegpt.interface.run_cloud_pilot','--manifest',str(manifest),'--run-slot',slot,'--targets-json',str(HERE/'evaluation-inputs.json'),'--authorized']
    with (HERE/(slot+'.stdout.log')).open('w') as out:
        process=subprocess.Popen(command,cwd=ROOT,stdout=out,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(ROOT/'src')})
        start=time.monotonic();rss_peak=0;disk_peak=0;termination=None;last=0
        while process.poll() is None:
            pids=[process.pid];marker=run/'worker_state.json'
            if marker.exists():
                try:
                    state=json.loads(marker.read_text())
                    if state['parent_pid']==process.pid and state['status']=='running':pids.append(state['pid'])
                except (ValueError,OSError):pass
            rss=0
            for pid in pids:
                try:rss+=psutil.Process(pid).memory_info().rss
                except psutil.NoSuchProcess:pass
            rss_peak=max(rss_peak,rss)
            size=0
            for path in run.rglob('*'):
                try:
                    if path.is_file():size+=path.stat().st_size
                except FileNotFoundError:pass
            disk_peak=max(size,disk_peak)
            if time.monotonic()-last>=10:
                with (HERE/'pilot-monitor.jsonl').open('a') as stream:stream.write(json.dumps({'slot':slot,'elapsed_s':time.monotonic()-start,'pid':process.pid,'combined_rss_bytes':rss,'output_bytes':size})+'\n')
                last=time.monotonic()
            if time.monotonic()-start>950 or rss>1024**3 or size>512*1024**2:
                termination='wall_or_resource_limit';process.terminate();process.wait(timeout=20)
                for pid in pids[1:]:
                    try:psutil.Process(pid).terminate()
                    except psutil.NoSuchProcess:pass
                break
            time.sleep(.5)
    record={'slot':slot,'command':command,'exit_code':process.returncode,'wall_elapsed_s':time.monotonic()-start,
        'combined_rss_peak_bytes':rss_peak,'output_peak_bytes':disk_peak,'termination':termination}
    if (run/'summary.json').exists():record['summary']=json.loads((run/'summary.json').read_text())
    results.append(record);save(HERE/'pilot-results.json',{'scope':'bounded real cloud integration pilot','slots':results,'claim_supported':False})
    print(json.dumps({'slot':slot,'exit_code':process.returncode,'frames':record.get('summary',{}).get('source_frames'),'elapsed_s':record['wall_elapsed_s']}),flush=True)
    if process.returncode!=0:break
for name,want in freeze.items():assert sha(ROOT/name)==want,name
print(json.dumps({'completed_slots':len(results),'all_technical_complete':len(results)==2 and all(v['exit_code']==0 for v in results),'scientific_claim_supported':False}),flush=True)
