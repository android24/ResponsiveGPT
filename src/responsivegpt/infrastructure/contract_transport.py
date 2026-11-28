"""Explicit deterministic transport fixture for local engineering only.

It runs behind the actual Jiekou/embedding protocols and durable request ledger.
It is never a language model, a user simulator, or a scientific-effect baseline.
No evaluator target or future environment program is accepted by this class.
"""
from pathlib import Path
from types import SimpleNamespace
import json,hashlib,fcntl,os
from ..domain.preference_state import canonical,content_hash
from .atomic_io import append_json_record

VERSION='zero_api_transport_fixture_v1'


class ContractTransport:
    def __init__(self,root,*,bias=0.,fault=None):
        self.root=Path(root);self.bias=bias;self.fault=fault or (lambda phase:None)
        self.calls=self.root/'provider_calls.jsonl'

    def _record(self,kind,request,response):
        # Both processes append complete fsynced records under a run-owned lock.
        with (self.root/'provider_calls.lock').open('a') as lock:
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX)
            append_json_record(self.calls,{'kind':kind,'request_hash':hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest(),
                'request':request,'response':response,'pid':os.getpid(),'fixture_version':VERSION})
            fcntl.flock(lock.fileno(),fcntl.LOCK_UN)
        self.fault('provider_returned')

    def chat(self,**kwargs):
        text=kwargs['messages'][-1]['content']
        if '[Control Output Contract]\n' in text:
            expected=json.JSONDecoder().raw_decode(text.rsplit('\n',1)[1])[0]
            answer={**expected,'longitudinal_bias_mps2':self.bias}
        else:
            try:payload=json.loads(text)
            except ValueError:payload=None
            if isinstance(payload,dict) and 'task' in payload and payload['task'].get('schema_version')=='preference_reasoning_v1':
                task=payload['task'];answer=dict(schema_version='preference_reasoning_v1',task_id=task['task_id'],
                    input_sha256=payload['input_sha256'],conclusions=task['required_conclusions'],proposal=task['permitted_proposal'])
            else:
                # Planning interface v2, short verifiable advisory only.
                answer={'risk_forecast':{'risk_level':'unknown','risk_trend':'unknown','time_horizon_s':2.,'main_risk_factors':[]},
                    'recommended_strategy':{'strategy':'keep_current','priority':'safety','rationale':'Current numerical constraints remain authoritative.'},
                    'reactive_guidance':{'fast_rule_hint':'Use the current observation and common checker.'},'confidence':.8,'diagnostics':{'fallback':False}}
        response=dict(model='contract-local-v1',usage=dict(prompt_tokens=6,completion_tokens=4,total_tokens=10),
                      choices=[{'message':{'content':canonical(answer)}}])
        self._record('chat',kwargs,response)
        return SimpleNamespace(model='contract-local-v1',usage=SimpleNamespace(**response['usage']),
            choices=[SimpleNamespace(message=SimpleNamespace(content=canonical(answer)))])

    def embedding(self,url,*,json,timeout):
        payload=json
        data=dict(embedding=[3.,4.,1.],prompt_eval_count=1)
        self._record('embedding',payload,data)
        return SimpleNamespace(text=__import__('json').dumps(data),raise_for_status=lambda:None)
