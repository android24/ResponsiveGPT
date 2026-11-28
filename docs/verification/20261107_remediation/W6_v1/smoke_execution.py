from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[4];sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.application.execution_runner import ExecutionRunner
from responsivegpt.application.execution_config import execution_config

def main():
 import socket
 def deny(*a,**k):raise AssertionError('No real socket in execution smoke')
 socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
 config=execution_config(max_frames=100,feedback_program='P2')
 targets={u:{'following_margin_s':2.731927,'comfort_jerk_mps3':.913512,'progress_speed_mps':23.48129} for u in config['users']}
 runner=ExecutionRunner(Path(sys.argv[1]),config,targets)
 try:print(json.dumps(runner.run(),ensure_ascii=False,indent=2))
 finally:runner.close()
if __name__=='__main__':main()
