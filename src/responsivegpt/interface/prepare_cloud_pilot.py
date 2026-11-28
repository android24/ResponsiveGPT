"""Offline .env -> bounded public manifest; actual inference is a separate CLI."""
import argparse,hashlib,json,re
from pathlib import Path
from urllib.parse import urlsplit
from ..infrastructure.account_config import load_private_env,compatible_api_settings
from ..infrastructure.cloud_backbone_env import configured_profile
from ..infrastructure.atomic_io import atomic_json
from ..application.call_identity import endpoint_identity
from ..application.execution_config import execution_config
from ..application.cloud_pilot import validate_cloud_config,cloud_settings
from ..simulation.feedback_evaluator import ControlledEvaluator

def configuration(family):
    env=load_private_env();profile,public=configured_profile(family,env);settings=compatible_api_settings(env)
    digest=env.get('OLLAMA_EMBED_DIGEST','')
    if not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Set OLLAMA_EMBED_DIGEST to the installed model SHA-256; see configuration guide')
    native=None
    if family=='claude':
        url=urlsplit(settings['base_url'])._replace(path='/anthropic',query='',fragment='').geturl()
        native=endpoint_identity(env.get('ANTHROPIC_BASE_URL') or url)
        if native!=endpoint_identity(url):raise PermissionError('Native endpoint must use the same configured provider at /anthropic')
    binding={'chat_model':profile['model'],'chat_endpoint':endpoint_identity(settings['base_url']),
        'embedding_model':env.get('OLLAMA_EMBED_MODEL','nomic-embed-text'),
        'embedding_endpoint':endpoint_identity(env.get('OLLAMA_BASE_URL','http://localhost:11434')),
        'embedding_digest':digest,'max_completion_tokens':2048,'timeout_s':45,'max_wall_time_s':360,
        'backbone_profile':profile,'native_endpoint':native}
    public.update(chat_endpoint=binding['chat_endpoint'],native_endpoint=native,
        embedding_model=binding['embedding_model'],embedding_endpoint=binding['embedding_endpoint'],
        embedding_digest=digest,credential_configured=bool(settings['api_key']),
        precedence=['.env','config/accounts.local.json','process environment'],inference_calls=0)
    return binding,public

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backbone',choices=['claude','qwen','deepseek'],required=True)
    p.add_argument('--check-config',action='store_true',help='Print public effective configuration only; no network or inference')
    p.add_argument('--output-dir',type=Path);p.add_argument('--targets-json',type=Path)
    p.add_argument('--run-slot',default='env_recheck');p.add_argument('--user-id',default='env-recheck')
    p.add_argument('--program',choices=['constant','brake_recover','pulse'],default='brake_recover')
    p.add_argument('--max-frames',type=int,default=30);p.add_argument('--max-attempts',type=int,default=40)
    p.add_argument('--max-tokens',type=int,default=110000);p.add_argument('--max-wall-time',type=int,default=360)
    p.add_argument('--authorized',action='store_true')
    args=p.parse_args(argv);binding,public=configuration(args.backbone)
    if args.check_config:
        print(json.dumps(public,ensure_ascii=False,indent=2));return 0
    if not args.authorized:p.error('--authorized is required to prepare a bounded model authorization')
    if args.output_dir is None or args.targets_json is None:p.error('--output-dir and --targets-json are required')
    if not re.fullmatch('[A-Za-z0-9_-]+',args.run_slot):p.error('run-slot must be a simple local identifier')
    if not (1<=args.max_frames<=300 and 1<=args.max_attempts<=210 and 1<=args.max_tokens<=500000 and 1<=args.max_wall_time<=900):
        p.error('Requested pilot scope exceeds existing hard bounds')
    evaluation=json.loads(args.targets_json.read_text());targets=evaluation['targets_by_slot'][args.run_slot]
    if set(targets)!={args.user_id}:raise ValueError('Independent target users must match the selected single user')
    ControlledEvaluator(targets,program='P2')
    cfg=execution_config(max_frames=args.max_frames,users=[args.user_id],programs=[args.program],feedback_program='P2',
        run_limits=dict(max_attempts=args.max_attempts,max_tokens=args.max_tokens,stop_on_unresolved=True));cfg.pop('inference_mode')
    binding['max_wall_time_s']=args.max_wall_time
    plan={'schema_version':'responsivegpt_env_prepared_pilot_v1','status':'AUTHORIZED_BOUNDED_PILOT','real_model_calls_authorized':True,
        'authorization_source':'Explicit --authorized for this single-use bounded manifest; does not authorize retries or formal studies.',
        'scope':'Public controlled-development compatibility recheck only; not a formal effect comparison or proof of generalization.',
        'binding':binding,'max_runs':1,'aggregate_max_attempts':args.max_attempts,'aggregate_max_tokens':args.max_tokens,
        'max_known_invalid_responses_per_run':3,'runs':{args.run_slot:{'config':cfg}},
        'failure_policy':'Stop new sends at existing budget/wall/three-invalid guard; no retry, fallback or unknown-call resume.',
        'target_visibility':'Independent evaluation input only; never include targets in model authorization or method config.'}
    out=args.output_dir.resolve();out.mkdir(parents=True,exist_ok=False)
    auth=out/'pilot-public-manifest.json';atomic_json(auth,plan)
    atomic_json(out/'evaluation-inputs.json',{'targets_by_slot':{args.run_slot:targets}})
    raw=auth.read_bytes();config=execution_config(**cfg,inference_mode='cloud_pilot',cloud_binding={**binding,
        'authorization_path':str(auth),'authorization_sha256':hashlib.sha256(raw).hexdigest(),'run_slot':args.run_slot})
    validate_cloud_config(config);cloud_settings(config)
    atomic_json(out/'configuration-check.json',{**public,'manifest_sha256':hashlib.sha256(raw).hexdigest(),
        'targets_in_authorization':False,'preparation_network_calls':0})
    for name in ['pilot-public-manifest.json','evaluation-inputs.json','configuration-check.json']:(out/name).chmod(0o444)
    print(json.dumps({'status':'PREPARED_NO_INFERENCE','model':binding['chat_model'],'manifest':str(auth),
        'run_slot':args.run_slot,'inference_calls':0},ensure_ascii=False));return 0

if __name__=='__main__':raise SystemExit(main())
