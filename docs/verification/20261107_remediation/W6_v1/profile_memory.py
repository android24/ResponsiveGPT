"""Diagnose the failed P1 resource run without changing production code."""
import sys,os,json,tracemalloc,gc,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]

def main():
    import psutil
    from responsivegpt.application.execution_runner import ExecutionRunner
    from responsivegpt.application.execution_config import execution_config
    def deny(*a,**k):raise AssertionError('Network blocked during memory diagnosis')
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    root=Path(sys.argv[1]);count=0
    def probe(phase):
        nonlocal count
        if phase!='complete':return
        count+=1
        if count%250:return
        gc.collect()
        snap=tracemalloc.take_snapshot()
        row={'frames':count,'rss':psutil.Process().memory_info().rss,'traced':tracemalloc.get_traced_memory(),
             'top':[str(s) for s in snap.statistics('lineno')[:20]]}
        with (root/'memory_profile.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
        print(json.dumps(row),flush=True)
    tracemalloc.start(10)
    config=execution_config(max_frames=1500,feedback_program='P1')
    targets={'sim-A':dict(following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129),
             'sim-B':dict(following_margin_s=1.618033,comfort_jerk_mps3=2.131415,progress_speed_mps=17.314159)}
    run=ExecutionRunner(root,config,targets,fault=probe)
    try:result=run.run()
    finally:run.close()
    print(result['status'],flush=True)

if __name__=='__main__':main()
