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
    from tests.test_w5_reasoning_integration import observation,permitted
    from responsivegpt.infrastructure.state_store import StateStore
    from responsivegpt.infrastructure.request_ledger import RequestLedger
    from responsivegpt.application.preference_committer import PreferenceCommitter
    from responsivegpt.application.preference_reasoning import PreferenceReasoner
    from responsivegpt.application.slow_tasks import SlowTaskStore,execute_slow_task
    from responsivegpt.application.longitudinal_risk import context_group_id
    from responsivegpt.application.runtime_resources import RunCacheBudget
    from responsivegpt.domain.preference_state import content_hash
    from types import SimpleNamespace
    root.mkdir(parents=True,exist_ok=False)
    store=StateStore(root/'preferences.sqlite',run_id='w5-stress:'+root.parent.name+':'+str(index),create=True)
    writer=PreferenceCommitter(store)
    for user in ('A','B'):writer.initialize(user)
    budget=RunCacheBudget(root/'private_cache_v1')
    session,requests,retriever=pipeline(root,writer,cache_budget=budget)
    model=session.reactive.llm
    ledger=RequestLedger(root/'requests.sqlite',run_id=store.run_id,identity_hash=content_hash({'source':json.loads((HERE/'source-identity.json').read_text()),'kind':'W5 offline transport fixture'}))
    model.bind_ledger(ledger)
    old_provider=model.client.chat.completions.create
    def provider(**kwargs):
        if model._usage_context!='preference':return old_provider(**kwargs)
        prompt=kwargs['messages'][-1]['content'];task=json.loads(prompt)['task']
        requests.append({'context':'preference','scope':model.call_identity(),'prompt':prompt,'snapshot':task['snapshot']})
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=6,completion_tokens=4,total_tokens=10),
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(permitted(task))))])
    model.client.chat.completions.create=provider
    box=SlowTaskStore(root/'slow.sqlite',run_id=store.run_id,method_identity={'source':sha(HERE/'source-identity.json'),'protocol':'W5 adaptation stress'},create=True)
    session.slow_tasks=box;reasoner=PreferenceReasoner(model)
    initial={k:v for k,v in observation().items() if k not in ('user_id','source_frame','source_time_s')}
    group=context_group_id('constant',initial)
    save(root/'ready.json',{'pid':os.getpid(),'run_id':store.run_id})
    while not start.exists():time.sleep(.05)
    started=time.time();tick_count=0;max_pending=0;expiry_times=[];requests_seen=0;admitted=0;slow_tasks=0;phases={};max_history=0
    with (root/'state_trace.jsonl').open('w') as trace, (root/'provider_requests.jsonl').open('w') as raw:
        for frame in range(10000):
            user='A' if (frame//100)%2==0 else 'B';now=frame/5
            if frame%5==0:
                model.set_request_scope(kind='fast',source_frame=frame,user_id=user)
                result=session.decide(scene(frame,headway=42),user_id=user,context_group_id=group,decision_id='d'+str(frame),longitudinal_observation=observation(user=user,frame=frame))
                assert result['numerical_risk']['validity']=='valid'
                admitted+=result['planning_hint_status']=='admitted'
                trace.write(json.dumps({'source_frame':frame,'user_id':user,'source_time_s':now,'kind':'decision','result':result},ensure_ascii=False)+'\n')
                tick_count+=1
                active=box.active(user)
                if active and active['status']=='queued':
                    status=box.execute(active['task_id'],lambda body:execute_slow_task(body,planning=session.planning,reasoner=reasoner))
                    assert status['status']=='responded',status;slow_tasks+=1
                for request in requests:
                    raw.write(json.dumps(request,ensure_ascii=False)+'\n')
                    phase=request['context'];phases[phase]=phases.get(phase,0)+1
                requests_seen+=len(requests);requests.clear();retriever.retrieve_docs_for_rag.reset_mock()
                max_history=max(max_history,*[len(h) for h in session.history.values()])
            if frame%100 in (1,56):
                temporary=frame%200 in (1,56)
                e=event('f'+str(frame),user=user,target_id='d'+str(frame-1),observed=(frame-1)/5,arrived=now,
                    scope='temporary' if temporary else 'persistent',expiry=now+4 if temporary else None,
                    dimension=('following_margin_s','comfort_jerk_mps3','progress_speed_mps')[(frame//100)%3],direction=1 if (frame//100)%2==0 else -1)
                received=session.submit_queued_feedback(user,e,now_s=now,context_group_id=group)
                assert received['status'] in ('queued','busy'),received
                trace.write(json.dumps({'source_frame':frame,'kind':'feedback','user_id':user,'event':e,'result':received})+'\n')
                if temporary:expiry_times.append((frame+20,user))
            for due,owner in list(expiry_times):
                if frame>=due:writer.expire(owner,now_s=now);expiry_times.remove((due,owner))
            snapshot=writer.snapshot(user,now_s=now,context_group_id=group);box.observe(snapshot)
            cache=budget.stats();assert cache['entries']<=256 and max_history<=64
            trace.write(json.dumps({'source_frame':frame,'episode_index':frame//300,'episode_elapsed_s':(frame%300)/5,
                'user_id':user,'source_time_s':now,'kind':'observation','profile_version':snapshot.profile_version,
                'profile_hash':snapshot.profile_hash,'effective_hash':snapshot.effective_hash,'cache_entries':cache['entries']})+'\n')
            if frame%100==0:
                max_pending=max(max_pending,*[sum(r['status']=='pending' for r in store.records('feedback',owner)) for owner in ('A','B')])
    for user in ('A','B'):
        active=box.active(user)
        if active and active['status']=='responded':box.collect(active['task_id'],writer)
    ledger_rows=ledger.rows();ledger.close()
    assert phases.get('preference',0)>0 and phases.get('planning',0)>0 and phases.get('reactive',0)==2000
    assert admitted>0 and slow_tasks>0
    save(root/'ledger-summary.json',{'rows':len(ledger_rows),'contexts':phases,'reported_tokens':sum(json.loads(r['usage'])['total_tokens'] for r in ledger_rows if r['usage'])})
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform!='darwin':rss*=1024
    output=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
    assert tick_count==2000 and not blocked and rss<=1024**3 and output<=512*1024**2 and max_pending<=32
    save(root/'result.json',{'result':'PASS','pid':os.getpid(),'run_id':store.run_id,'source_frames':10000,'decision_ticks':tick_count,
         'users':{u:{'state':store.load(u).to_dict(),'decisions':len(store.records('decisions',u)),
                     'feedback':len(store.records('feedback',u)),'versions':len(store.records('versions',u))} for u in ('A','B')},
         'provider_requests':requests_seen,'contexts':phases,'planning_hints_admitted':admitted,'slow_tasks_executed':slow_tasks,'history_peak':max_history,'rss_bytes':rss,'output_bytes':output,'elapsed_s':time.time()-started,
         'cache':budget.stats(),'max_pending':max_pending,'blocked_socket_attempts':len(blocked),'real_network_calls':0,
         'scope':'actual builder/fast/planning/RAG, numerical constraints, SQLite state, private memory, durable slow queue and preference reasoner with the real request ledger; only provider transports replaced. One executor sequentially services both clients here; separate-process nonblocking proof is in regression07. No env.step or scientific language-effect claim.'})

def parent(output):
    import psutil
    output.mkdir(parents=True,exist_ok=False)
    final=json.loads((HERE/'regression07/result.json').read_text());assert final['success']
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
             'scope':'W5 typed integration stress, supplemental to independent full G2 replay runner recovery/resource validation'})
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
