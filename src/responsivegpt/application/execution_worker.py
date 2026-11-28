"""One owned slow process with its own clients, ledger handle and cache partition."""
import multiprocessing as mp
import os,time,json
from pathlib import Path
from ..infrastructure.atomic_io import atomic_json,append_json_record
from ..infrastructure.request_ledger import RequestUnresolved
from ..infrastructure.llm_jiekou import LLMBudgetExceeded
from .execution_components import model_components
from .slow_tasks import SlowTaskStore,execute_slow_task


def slow_worker(pipe,root,run_id,identity_hash,config,fault_spec=None):
    # This engineering entry has no network permission, even if a fixture regresses.
    import socket
    def deny(*args,**kwargs):raise AssertionError('Real network forbidden in offline execution worker')
    if config['inference_mode']=='offline_contract':
        socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    from .execution_faults import ExecutionFault
    model,planning,reasoner,ledger,budget,transport=model_components(root,run_id,identity_hash,config,role='slow',fault=ExecutionFault(root,fault_spec))
    inbox=SlowTaskStore(Path(root)/'slow.sqlite',run_id=run_id,method_identity={'identity_hash':identity_hash,'source_protocol':'responsivegpt_execution_w6_v1'})
    pipe.send({'status':'ready','pid':os.getpid()})
    try:
        while True:
            task_id=pipe.recv()
            if task_id is None:break
            result=inbox.execute(task_id,lambda body:execute_slow_task(body,planning=planning,reasoner=reasoner))
            atomic_json(Path(root)/'slow_cache_stats.json',budget.stats())
            pipe.send(result)
    except EOFError:pass
    finally:
        ledger.close();pipe.close()


class SlowProcess:
    def __init__(self,root,owned,config,*,fault_spec=None):
        self.root=Path(root);marker=self.root/'worker_state.json'
        if marker.exists():
            prior=json.loads(marker.read_text())
            if prior['run_id']!=owned.run_id:raise ValueError('Foreign slow worker owner')
            if prior['status']!='stopped':
                try:os.kill(prior['pid'],0)
                except ProcessLookupError:pass
                else:raise RuntimeError('Earlier owned worker still exists; wait for its outcome before explicit resume')
        ctx=mp.get_context('spawn');self.pipe,child=ctx.Pipe()
        self.process=ctx.Process(target=slow_worker,args=(child,str(root),owned.run_id,owned.identity_hash,config,fault_spec),daemon=True)
        self.process.start();child.close()
        if not self.pipe.poll(30):raise RuntimeError('Slow worker initialization failed')
        ready=self.pipe.recv()
        atomic_json(marker,{'run_id':owned.run_id,'pid':self.process.pid,'parent_pid':os.getpid(),'status':'running'})
        append_json_record(self.root/'worker_lifecycle.jsonl',{'event':'started',**ready,'run_id':owned.run_id})
        self.run_id=owned.run_id

    def execute_and_wait(self,task_id,*,inbox,ledger):
        row=inbox.get(task_id)
        if row.get('result') and json.loads(row['result']).get('error_type') in ('LLMBudgetExceeded','ReservationExceeded'):
            raise LLMBudgetExceeded('run','run_budget',ledger.run_limits['max_tokens'])
        if row['status'] in ('dispatched','unresolved'):
            recovered=inbox.reconcile_response(task_id,ledger)
            if recovered['status']=='unresolved':raise RequestUnresolved(recovered['reason'])
            row=inbox.get(task_id)
        if row['status']!='queued':return {'status':row['status'],'replayed_locally':True}
        self.pipe.send(task_id)
        while not self.pipe.poll(.1):
            if not self.process.is_alive():raise RequestUnresolved('Slow worker stopped; preserve scoped request and task journal')
        try:result=self.pipe.recv()
        except (EOFError,ConnectionResetError):raise RequestUnresolved('Slow worker exited; preserve raw response for local reconciliation') from None
        if result['status']=='failed':
            if result.get('error_type') in ('LLMBudgetExceeded','ReservationExceeded'):
                raise LLMBudgetExceeded('run','run_budget',ledger.run_limits['max_tokens'])
            scoped=inbox.reconcile_response(task_id,ledger)
            if scoped['status']=='unresolved':raise RequestUnresolved('Slow request outcome unknown; no automatic redispatch')
        return result

    def close(self):
        if not hasattr(self,'process'):return
        if self.process.is_alive():
            try:self.pipe.send(None)
            except (BrokenPipeError,EOFError):pass
            self.process.join(10)
            if self.process.is_alive():self.process.terminate();self.process.join(10)
        self.pipe.close()
        atomic_json(self.root/'worker_state.json',{'run_id':self.run_id,'pid':self.process.pid,'parent_pid':os.getpid(),'status':'stopped'})
        append_json_record(self.root/'worker_lifecycle.jsonl',{'event':'stopped','pid':self.process.pid,'exit_code':self.process.exitcode})
