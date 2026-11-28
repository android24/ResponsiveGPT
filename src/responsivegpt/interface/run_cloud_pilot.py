"""Manifest-authorized existing cloud model; no implicit retries or fallback."""
import argparse,hashlib,json
from pathlib import Path
from ..application.cloud_pilot import validate_cloud_config
from ..application.execution_config import execution_config
from ..application.execution_runner import ExecutionRunner
from ..application.cloud_pilot import cloud_settings
from ..infrastructure.atomic_io import atomic_json

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--manifest',type=Path,required=True);p.add_argument('--run-slot',required=True)
    p.add_argument('--targets-json',type=Path,required=True)
    p.add_argument('--authorized',action='store_true',required=True);args=p.parse_args(argv)
    raw=args.manifest.read_bytes();manifest=json.loads(raw);slot=manifest['runs'][args.run_slot]
    if any(set(spec)!={'config'} for spec in manifest['runs'].values()):raise PermissionError('Model authorization must not carry hidden evaluation targets')
    binding={**manifest['binding'],'authorization_path':str(args.manifest.resolve()),'authorization_sha256':hashlib.sha256(raw).hexdigest(),'run_slot':args.run_slot}
    config=execution_config(**slot['config'],inference_mode='cloud_pilot',cloud_binding=binding)
    validate_cloud_config(config)
    root=args.manifest.parent/'runs'/args.run_slot
    if root.exists():raise FileExistsError('Cloud pilot slots are single use; do not automatically resume or resend')
    # Read-only local model metadata, not a paid inference. Pin the installed
    # model before any cloud request; only public simulation/KB text is sent.
    import requests
    env,_=cloud_settings(config)
    response=requests.get(env.get('OLLAMA_BASE_URL','http://localhost:11434').rstrip('/')+'/api/tags',timeout=5)
    response.raise_for_status();inventory=response.json();name=binding['embedding_model']
    name=name if ':' in name else name+':latest'
    matches=[x for x in inventory.get('models',[]) if x.get('name')==name]
    if len(matches)!=1 or matches[0].get('digest')!=binding['embedding_digest']:raise ValueError('Local embedding digest changed')
    atomic_json(args.manifest.parent/(args.run_slot+'.embedding-preflight.json'),{'model':name,'digest':matches[0]['digest'],'paid_inference':False})
    targets=json.loads(args.targets_json.read_text())['targets_by_slot'][args.run_slot]
    runner=ExecutionRunner(root,config,targets)
    try:
        result=runner.run();print(json.dumps({'status':result['status'],'source_frames':result['source_frames'],'cost':result['cost'],'claim_supported':False}))
        return 0 if result['technical_complete'] else 2
    finally:runner.close()

if __name__=='__main__':raise SystemExit(main())
