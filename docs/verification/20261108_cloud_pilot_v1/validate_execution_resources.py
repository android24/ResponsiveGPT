"""Four owned full execution runs, real slow processes, declared frame maximum."""
import argparse,hashlib,json,os,socket,subprocess,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def worker(root,index,start):
    blocked=[]
    def deny(*a,**k):blocked.append(True);raise AssertionError('Network blocked in full execution resources')
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    from responsivegpt.application.execution_runner import ExecutionRunner
    from responsivegpt.application.execution_config import execution_config
    config=execution_config(max_frames=10000,feedback_program='P1' if index%2==0 else 'P2')
    targets={'sim-A':dict(following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129),
             'sim-B':dict(following_margin_s=1.618033,comfort_jerk_mps3=2.131415,progress_speed_mps=17.314159)}
    fault=dict(phase='response_recorded',context='planning',name='resource_worker_known_response') if index==0 else None
    run=ExecutionRunner(root,config,targets,worker_fault=fault)
    save(root/'ready.json',{'pid':os.getpid(),'worker_pid':run.worker.process.pid,'run_id':run.owned.run_id})
    while not start.exists():time.sleep(.05)
    try:result=run.run()
    finally:run.close()
    if index==0:
        assert result['status']=='unresolved_request_stop' and result['source_frames']==1
        save(root/'first_attempt_summary.json',result)
        # No first complete frame checkpoint existed; preserve and replay the
        # journaled provider response rather than resending the slow request.
        run=ExecutionRunner(root,config,targets,resume=True)
        try:result=run.run()
        finally:run.close()
    assert result['technical_complete'] and result['source_frames']==10000 and not blocked
    save(root/'resource_final_summary.json',result)
    if index==0:
        before=(root/'provider_calls.jsonl').read_bytes();cost=result['cost'];trace_sha=sha(root/'trajectory.jsonl.gz')
        run=ExecutionRunner(root,config,targets,resume=True)
        try:again=run.run()
        finally:run.close()
        assert (root/'provider_calls.jsonl').read_bytes()==before and again['cost']==cost and sha(root/'trajectory.jsonl.gz')==trace_sha
        save(root/'completed_resume.json',{'result':'PASS','added_provider_calls':0,'cost_equal':True,'trajectory_sha256_equal':True,'summary':again})
    output=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
    assert output<=512*1024**2,output
    save(root/'resource_result.json',{'result':'PASS','index':index,'run_id':result['run_id'],'source_frames':10000,
        'output_bytes':output,'real_network_calls':0,'blocked_socket_attempts':len(blocked),'combined_cache_peak_bound':256,
        'feedback_program':config['feedback_program'],'initial_and_final_summary':str(root/'resource_final_summary.json')})


def parent(output,tests_result):
    import psutil
    output.mkdir(parents=True,exist_ok=False)
    tests=json.loads(tests_result.read_text());assert tests['success']
    code=tests['source_sha256']
    for p,want in code.items():assert sha(ROOT/p)==want,p
    save(output/'source-identity.json',code)
    save(output/'manifest.json',{'scope':'Full primary longitudinal execution including source-time IO barrier, process-owned slow worker, global request ledger and 128+128 caches',
        'contract_parameters_sha256':sha(ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json'),
        'tests_result':str(tests_result),'source_files':len(code),'real_api_calls':0,'independent_concurrent_runs':4,'source_frames_per_run':10000,
        'users_per_run':2,'max_rss_bytes_per_run_including_worker':1024**3,'max_output_bytes_per_run':512*1024**2})
    start=output/'start';children=[];logs=[];commands=[];peaks={i:0 for i in range(4)};overlap=0
    try:
        for i in range(4):
            log=(output/f'worker_{i}.log').open('w');logs.append(log)
            cmd=[sys.executable,str(Path(__file__).resolve()),'--worker',str(output/f'run_{i}'),'--index',str(i),'--start',str(start)]
            child=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(ROOT/'src')});children.append(child)
            commands.append({'pid':child.pid,'command':cmd})
        save(output/'commands.json',commands)
        until=time.monotonic()+120
        while not all((output/f'run_{i}/ready.json').exists() for i in range(4)):
            if any(c.poll() is not None for c in children):raise RuntimeError('Execution resource initialization failed')
            if time.monotonic()>until:raise TimeoutError('Execution resource barrier')
            time.sleep(.1)
        start.write_text('four full execution runners ready')
        last=0;disk_last=0;disk_peaks={i:0 for i in range(4)}
        while any(c.poll() is None for c in children):
            alive=[];snapshot=[]
            for i,c in enumerate(children):
                if c.poll() is not None:continue
                alive.append(c.pid);pids=[c.pid];marker=output/f'run_{i}/worker_state.json'
                if marker.exists():
                    try:
                        state=json.loads(marker.read_text())
                        if state['status']=='running':pids.append(state['pid'])
                    except (ValueError,OSError):pass
                rss=0
                for pid in pids:
                    try:rss+=psutil.Process(pid).memory_info().rss
                    except psutil.NoSuchProcess:pass
                peaks[i]=max(peaks[i],rss);assert rss<=1024**3,(i,rss)
                snapshot.append({'index':i,'owned_pids':pids,'combined_rss_bytes':rss})
            overlap=max(overlap,len(alive))
            if time.monotonic()-disk_last>=1:
                for i in range(4):
                    size=0
                    for path in (output/f'run_{i}').rglob('*'):
                        try:
                            if path.is_file():size+=path.stat().st_size
                        except FileNotFoundError:pass
                    disk_peaks[i]=max(disk_peaks[i],size);assert size<=512*1024**2,(i,'output_bytes',size)
                disk_last=time.monotonic()
            if time.monotonic()-last>=10:
                row={'wall_time_s':time.time(),'live_run_pids':alive,'processes':snapshot,'per_run_combined_peak_bytes':peaks}
                with (output/'monitor.jsonl').open('a') as out:out.write(json.dumps(row)+'\n')
                print(json.dumps(row),flush=True);last=time.monotonic()
            time.sleep(.1)
        assert all(c.returncode==0 for c in children),[c.returncode for c in children]
        results=[json.loads((output/f'run_{i}/resource_result.json').read_text()) for i in range(4)]
        assert overlap==4 and len({r['run_id'] for r in results})==4
        for p,want in code.items():assert sha(ROOT/p)==want,p
        save(output/'result.json',{'result':'PASS','command':sys.argv,'concurrent_observed':overlap,'runs':results,
            'per_run_combined_rss_peak_bytes':peaks,'sampled_output_peak_bytes':disk_peaks,'source_unchanged':True,'completed_resume_added_provider_calls':0})
        print(json.dumps({'result':'PASS','runs':4,'source_frames_per_run':10000}),flush=True)
    except BaseException as exc:
        save(output/'failure.json',{'error_type':type(exc).__name__,'reason':str(exc),'peaks':peaks})
        for c in children:
            if c.poll() is None:c.terminate()
        raise
    finally:
        for log in logs:log.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--worker',type=Path);p.add_argument('--index',type=int);p.add_argument('--start',type=Path)
    p.add_argument('--output-dir',type=Path);p.add_argument('--tests-result',type=Path);a=p.parse_args()
    if a.worker:worker(a.worker,a.index,a.start)
    else:parent(a.output_dir.resolve(),a.tests_result.resolve())
