"""Single-use, serial named-backbone checks; never retry or choose replacements."""
from pathlib import Path
import hashlib,json,os,subprocess,sys,time
import psutil
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
gate=subprocess.run([sys.executable,'scripts/check_route_acceptance.py','--before','G5'],cwd=ROOT,text=True,capture_output=True)
save(HERE/'paid-entry-gate.json',{'command':['scripts/check_route_acceptance.py','--before','G5'],'exit_code':gate.returncode,'output':json.loads(gate.stdout)})
assert gate.returncode==0
plan=json.loads((HERE/'suite-plan.json').read_text());freeze=json.loads((HERE/'cloud-source-freeze.json').read_text());results=[]
for name,want in freeze.items():assert sha(ROOT/name)==want,name
assert len(plan['cases'])==3 and plan['conservative_combined_max_attempts']<=180 and plan['conservative_combined_max_tokens']<=450000
for case in plan['cases']:
    manifest=ROOT/case['manifest'];assert sha(manifest)==case['manifest_sha256'];assert sha(ROOT/case['profile_path'])==case['profile_sha256']
    d=manifest.parent;run=d/'runs/env_recheck'
    if run.exists():raise FileExistsError('Do not rerun or resume a paid slot: '+case['name'])
    cmd=[sys.executable,'-m','responsivegpt.interface.run_cloud_pilot','--manifest',str(manifest),'--run-slot','env_recheck','--targets-json',str(d/'evaluation-inputs.json'),'--authorized']
    with (d/'env_recheck.stdout.log').open('x') as log:
        process=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(ROOT/'src')})
        start=time.monotonic();rss_peak=disk_peak=0;last=0;termination=None
        while process.poll() is None:
            pids=[process.pid];marker=run/'worker_state.json'
            if marker.exists():
                try:
                    state=json.loads(marker.read_text())
                    if state['parent_pid']==process.pid and state['status']=='running':pids.append(state['pid'])
                except (ValueError,OSError):pass
            rss=0;size=0
            for pid in pids:
                try:rss+=psutil.Process(pid).memory_info().rss
                except psutil.NoSuchProcess:pass
            for path in run.rglob('*'):
                try:
                    if path.is_file():size+=path.stat().st_size
                except FileNotFoundError:pass
            rss_peak=max(rss_peak,rss);disk_peak=max(disk_peak,size)
            if time.monotonic()-last>=10:
                with (d/'monitor.jsonl').open('a') as stream:stream.write(json.dumps({'elapsed_s':time.monotonic()-start,'pid':process.pid,'combined_rss_bytes':rss,'output_bytes':size})+'\n')
                last=time.monotonic()
            if time.monotonic()-start>410 or rss>1024**3 or size>512*1024**2:
                termination='wall_or_resource_limit';process.terminate()
                try:process.wait(timeout=20)
                except subprocess.TimeoutExpired:process.kill();process.wait()
                for pid in pids[1:]:
                    try:psutil.Process(pid).terminate()
                    except psutil.NoSuchProcess:pass
                break
            time.sleep(.5)
    record={'name':case['name'],'model':case['model'],'slot':'env_recheck','command':cmd,'exit_code':process.returncode,
        'wall_elapsed_s':time.monotonic()-start,'combined_rss_peak_bytes':rss_peak,'output_peak_bytes':disk_peak,'termination':termination}
    if (run/'summary.json').exists():record['summary']=json.loads((run/'summary.json').read_text())
    save(d/'pilot-results.json',{'slots':[record],'claim_supported':False,'scope':'One bounded technical episode, not a scientific comparison.'})
    results.append(record);save(HERE/'integration-results.json',{'results':results,'claim_supported':False,'no_retry_or_fallback':True})
    print(json.dumps({'model':case['model'],'exit_code':record['exit_code'],'frames':record.get('summary',{}).get('source_frames'),'elapsed_s':record['wall_elapsed_s']}),flush=True)
for name,want in freeze.items():assert sha(ROOT/name)==want,name
print(json.dumps({'attempted_models':len(results),'technical_complete_models':sum(v.get('summary',{}).get('technical_complete',False) for v in results),'claim_supported':False}),flush=True)
