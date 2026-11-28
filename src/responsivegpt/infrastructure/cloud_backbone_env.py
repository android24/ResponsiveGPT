"""Resolve only public backbone settings; never serialize a credential."""
from pathlib import Path
import hashlib,json
from .cloud_backbone import validate_profile

ROOT=Path(__file__).resolve().parents[3]
SETTINGS={
    'claude':('CLAUDE_MODEL','CLAUDE_PROFILE','claude_sonnet55.json'),
    'qwen':('QWEN_MODEL','QWEN_PROFILE','qwen38_27b.json'),
    'deepseek':('DEEPSEEK_MODEL','DEEPSEEK_PROFILE','deepseek_v4pro.json'),
}

def configured_profile(family,env):
    if family not in SETTINGS:raise ValueError('Choose claude, qwen or deepseek')
    model_key,path_key,filename=SETTINGS[family]
    if not env.get(model_key):raise ValueError('Missing '+model_key+'; see .env.example')
    path=Path(env.get(path_key) or 'config/cloud_backbones_v1/'+filename)
    path=path if path.is_absolute() else ROOT/path
    raw=path.read_bytes();profile=validate_profile(json.loads(raw))
    if profile['family']!=family or profile['model']!=env[model_key]:raise PermissionError('Model/profile mismatch for '+model_key)
    public={'model_key':model_key,'profile_key':path_key,'model':profile['model'],'profile_path':str(path.resolve()),
        'profile_sha256':hashlib.sha256(raw).hexdigest(),'transport':profile['transport'],'generation':profile['generation']}
    return profile,public

def validate_configured_profile(profile,env):
    """Old explicit manifests remain valid when no new environment keys exist."""
    model_key,path_key,_=SETTINGS[profile['family']]
    if model_key not in env and path_key not in env:return
    current,_=configured_profile(profile['family'],env)
    if current!=profile:raise PermissionError('Environment/profile changed after manifest freeze; prepare a new manifest')
