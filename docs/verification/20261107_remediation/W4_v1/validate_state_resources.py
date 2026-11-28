"""Offline state/session stress; four owned stores, two users each, 10000 source observations."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import socket
import subprocess
import sys
import time
import types

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
package=types.ModuleType('tests');package.__path__=[str(ROOT/'tests')];sys.modules['tests']=package
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def worker(root,index,start):
    blocked=[]
    def deny(*a,**kw):blocked.append(True);raise AssertionError('State stress forbids real network')
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    from tests.test_remediation_snapshot_integration import pipeline
    from tests.preference_fixture import scene,event
    from responsivegpt.infrastructure.state_store import StateStore
    from responsivegpt.application.preference_committer import PreferenceCommitter
    from responsivegpt.application.preference_session import transparent_proposer
    from responsivegpt.application.runtime_resources import RunCacheBudget
    root.mkdir(parents=True,exist_ok=False)
    store=StateStore(root/'preferences.sqlite',run_id='state-stress:'+root.parent.name+':'+str(index),create=True)
    writer=PreferenceCommitter(store)
    for user in ('A','B'):writer.initialize(user)
    budget=RunCacheBudget(root/'private_cache_v1')
    session,requests,retriever=pipeline(root,writer,cache_budget=budget)
    save(root/'ready.json',{'pid':os.getpid(),'run_id':store.run_id})
    while not start.exists():time.sleep(.05)
    started=time.time();tick_count=0;max_pending=0;expiry_times=[];requests_seen=0
    with (root/'state_trace.jsonl').open('w') as trace:
        for frame in range(10000):
            user='A' if (frame//5)%2==0 else 'B'
            now=frame/5
            if frame%5==0:
                result=session.decide(scene(frame),user_id=user,context_group_id='constant_gap40_speed20_fixture',decision_id='d'+str(frame))
                trace.write(json.dumps({'source_frame':frame,'user_id':user,'source_time_s':now,'kind':'decision','result':result},ensure_ascii=False)+'\n')
                tick_count+=1
                with (root/'provider_requests.jsonl').open('a') as stream:
                    for request in requests:stream.write(json.dumps(request,ensure_ascii=False)+'\n')
                requests_seen+=len(requests);requests.clear()
                retriever.retrieve_docs_for_rag.reset_mock()
            if frame%100 in (1,6):
                temporary=frame%200 in (1,6)
                e=event('f'+str(frame),user=user,target_id='d'+str(frame-1),observed=(frame-1)/5,arrived=now,
                    scope='temporary' if temporary else 'persistent',expiry=now+2 if temporary else None,
                    dimension=('following_margin_s','comfort_jerk_mps3','progress_speed_mps')[(frame//100)%3],direction=1 if (frame//100)%2==0 else -1)
                applied=session.submit_feedback(user,e,now_s=now,proposer=transparent_proposer)
                assert applied['status'] in ('committed','no_change'),applied
                trace.write(json.dumps({'source_frame':frame,'kind':'feedback','user_id':user,'event':e,'result':applied})+'\n')
                if temporary:expiry_times.append((frame+10,user))
            for due,owner in list(expiry_times):
                if frame>=due:writer.expire(owner,now_s=now);expiry_times.remove((due,owner))
            snapshot=writer.snapshot(user,now_s=now,context_group_id='constant_gap40_speed20_fixture')
            cache=budget.stats();assert cache['entries']<=256
            trace.write(json.dumps({'source_frame':frame,'user_id':user,'source_time_s':now,'kind':'observation',
                'profile_version':snapshot.profile_version,'profile_hash':snapshot.profile_hash,'effective_hash':snapshot.effective_hash,'cache_entries':cache['entries']})+'\n')
            if frame%100==0:
                max_pending=max(max_pending,*[sum(r['status']=='pending' for r in store.records('feedback',owner)) for owner in ('A','B')])
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform!='darwin':rss*=1024
    output=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
    assert tick_count==2000 and not blocked and rss<=1024**3 and output<=512*1024**2 and max_pending<=32
    save(root/'result.json',{'result':'PASS','pid':os.getpid(),'run_id':store.run_id,'source_frames':10000,'decision_ticks':tick_count,
         'users':{u:{'state':store.load(u).to_dict(),'decisions':len(store.records('decisions',u)),
                     'feedback':len(store.records('feedback',u)),'versions':len(store.records('versions',u))} for u in ('A','B')},
         'provider_requests':requests_seen,'rss_bytes':rss,'output_bytes':output,'elapsed_s':time.time()-started,
         'cache':budget.stats(),'max_pending':max_pending,'blocked_socket_attempts':len(blocked),'real_network_calls':0,
         'scope':'actual builder/fast/planning/RAG and new SQLite state/session, deterministic transport fixture; no env.step or LLM preference proposer claim'})

def parent(output):
    import psutil
    output.mkdir(parents=True,exist_ok=False)
    final=json.loads((HERE/'final7/result.json').read_text());assert final['success']
    for name,wanted in final['source_sha256'].items():assert sha(ROOT/name)==wanted,name
    save(output/'source-identity.json',final['source_sha256'])
    start=output/'start';processes=[];logs=[];peaks={};overlap=0;commands=[]
    try:
        for i in range(4):
            log=(output/f'worker_{i}.log').open('w');logs.append(log)
            cmd=[sys.executable,str(Path(__file__).resolve()),'--worker-root',str(output/f'run_{i}'),'--index',str(i),'--start',str(start)]
            processes.append(subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}))
            commands.append({'pid':processes[-1].pid,'command':cmd,'log':str(log.name)})
        save(output/'commands.json',commands)
        deadline=time.monotonic()+120
        while not all((output/f'run_{i}/ready.json').exists() for i in range(4)):
            if any(p.poll() is not None for p in processes):raise RuntimeError('Worker initialization failed')
            if time.monotonic()>deadline:raise TimeoutError('Start barrier')
            time.sleep(.1)
        start.write_text('all four state workers ready')
        last=0
        while any(p.poll() is None for p in processes):
            live=[]
            for i,p in enumerate(processes):
                if p.poll() is None:
                    live.append(p.pid)
                    try:rss=psutil.Process(p.pid).memory_info().rss
                    except psutil.NoSuchProcess:rss=0
                    peaks[i]=max(peaks.get(i,0),rss)
                    if rss>1024**3:raise RuntimeError('Frozen RSS bound exceeded')
            overlap=max(overlap,len(live))
            if time.monotonic()-last>=10:
                record={'wall_time_s':time.time(),'live_pids':live,'rss_peaks':peaks,'maximum_live_workers':overlap}
                with (output/'monitor.jsonl').open('a') as f:f.write(json.dumps(record)+'\n')
                print(json.dumps(record),flush=True);last=time.monotonic()
            time.sleep(.2)
        assert all(p.returncode==0 for p in processes)
        results=[json.loads((output/f'run_{i}/result.json').read_text()) for i in range(4)]
        assert overlap==4 and len({r['run_id'] for r in results})==4
        assert all(sha(ROOT/name)==wanted for name,wanted in final['source_sha256'].items())
        save(output/'result.json',{'result':'PASS','command':sys.argv,'concurrent_observed':overlap,'runs':results,'source_unchanged':True,
             'scope':'G3 state/session stress, supplemental to the separate complete G2 replay runner recovery/resource validation'})
        print(json.dumps({'result':'PASS','runs':4,'source_frames_per_run':10000,'users_per_store':2}),flush=True)
    except BaseException as exc:
        save(output/'failure.json',{'error':str(exc),'rss_peaks':peaks})
        for p in processes:
            if p.poll() is None:p.terminate()
        raise
    finally:
        for log in logs:log.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output-dir',type=Path);p.add_argument('--worker-root',type=Path)
    p.add_argument('--index',type=int);p.add_argument('--start',type=Path);a=p.parse_args()
    if a.worker_root:worker(a.worker_root,a.index,a.start)
    else:parent(a.output_dir.resolve())
