"""Real subprocess fault boundaries for the actual longitudinal entry."""
import json,sys,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.application.execution_runner import ExecutionRunner
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_faults import ExecutionFault


def main():
 root=Path(sys.argv[1]);spec=json.loads(sys.argv[2]);resume=sys.argv[3]=='resume'
 def deny(*a,**k):raise AssertionError('No network in execution fault worker')
 socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
 config=execution_config(max_frames=50,feedback_program='P2')
 targets={u:dict(following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129) for u in config['users']}
 runner=ExecutionRunner(root,config,targets,resume=resume,
  fault=ExecutionFault(root,spec) if not spec.get('worker') else None,worker_fault=spec if spec.get('worker') else None)
 try:
  result=runner.run();print(json.dumps(result));return 0 if result['technical_complete'] else 2
 finally:runner.close()
if __name__=='__main__':raise SystemExit(main())
