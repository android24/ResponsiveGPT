"""Explicit local engineering CLI. Does not load private model configuration."""
import argparse,json,socket
from pathlib import Path
from ..application.execution_config import execution_config
from ..application.execution_runner import ExecutionRunner


def main(argv=None):
    p=argparse.ArgumentParser(description='Execute the frozen local longitudinal task with zero-API transports')
    p.add_argument('--offline-contract',action='store_true',required=True)
    p.add_argument('--run-dir',type=Path,required=True);p.add_argument('--resume',action='store_true')
    p.add_argument('--max-frames',type=int,default=300)
    p.add_argument('--protocol',choices=('adaptation','online_predict_then_feedback','frozen_evaluation'),default='online_predict_then_feedback')
    p.add_argument('--feedback-program',choices=('P1','P2'),default='P1')
    p.add_argument('--update-rule',choices=('risk_conditioned','transparent'),default='risk_conditioned')
    p.add_argument('--reasoning-mode',choices=('direct','generic','structured'),default='structured')
    p.add_argument('--targets-json',type=Path)
    p.add_argument('--max-requests',type=int,default=50000);p.add_argument('--max-tokens',type=int,default=100000000)
    args=p.parse_args(argv)
    # Offline means no actual network, including accidentally restored clients.
    def deny(*a,**k):raise AssertionError('Real socket denied in offline-contract execution')
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    config=execution_config(max_frames=args.max_frames,protocol=args.protocol,feedback_program=args.feedback_program,
        update_rule=args.update_rule,reasoning_mode=args.reasoning_mode,
        run_limits=dict(max_attempts=args.max_requests,max_tokens=args.max_tokens,stop_on_unresolved=True))
    # These are declared engineering fixtures, never formal hidden holdouts.
    targets=json.loads(args.targets_json.read_text()) if args.targets_json else {
        'sim-A':dict(following_margin_s=2.7,comfort_jerk_mps3=1.0,progress_speed_mps=23.),
        'sim-B':dict(following_margin_s=1.6,comfort_jerk_mps3=2.0,progress_speed_mps=17.)}
    runner=ExecutionRunner(args.run_dir,config,targets,resume=args.resume)
    try:
        result=runner.run();print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result['technical_complete'] else 2
    finally:runner.close()

if __name__=='__main__':raise SystemExit(main())
