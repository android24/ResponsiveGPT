"""Public, explicit wire policies for the three authorized execution backbones.

These codecs never retry, repair model text, weaken task validators, or own
preference state. The shared chat model retains the durable request lifecycle.
"""
from copy import deepcopy
from types import SimpleNamespace
import json,math
from openai import APIConnectionError,APIStatusError,APITimeoutError
import httpx

VERSION='responsivegpt_cloud_backbone_v1'
MODELS={
    'claude':'claude-sonnet-5-5',
    'qwen':'qwen/qwen3.8-27b',
    'deepseek':'deepseek/deepseek-v4-pro',
}
FIELDS={'schema_version','family','model','transport','generation','reported_model_ids'}

def validate_profile(profile):
    if not isinstance(profile,dict) or set(profile)!=FIELDS or profile['schema_version']!=VERSION:
        raise PermissionError('Explicit public backbone profile required')
    family=profile['family']
    if family not in MODELS or profile['model']!=MODELS[family]:raise PermissionError('Backbone is outside the three named models')
    expected_transport='anthropic_messages' if family=='claude' else 'openai_chat'
    if profile['transport']!=expected_transport:raise PermissionError('Backbone transport mismatch')
    canonical={MODELS[family],MODELS[family].split('/',1)[-1]}
    reported=profile['reported_model_ids']
    if (not isinstance(reported,list) or not reported or len(reported)!=len(set(reported))
            or not all(isinstance(v,str) and v.casefold() in canonical for v in reported)):
        raise PermissionError('Only explicit names of this same release may be accepted')
    g=profile['generation']
    if family=='claude':
        if (not isinstance(g,dict) or set(g)!={'thinking_type','effort'}
                or g['thinking_type'] not in ('between_tools','adaptive') or g['effort'] not in ('low','medium','high')):
            raise PermissionError('Unsupported Sonnet 5.5 thinking/effort policy')
    else:
        key='enable_thinking' if family=='qwen' else 'thinking_type'
        if not isinstance(g,dict) or set(g)!={key,'temperature'}:raise PermissionError('Explicit generation policy required')
        if (type(g['temperature']) not in (int,float) or not math.isfinite(g['temperature'])
                or not 0<=g['temperature']<=2):raise PermissionError('Invalid sampling policy')
        if family=='qwen' and type(g[key]) is not bool:raise PermissionError('Explicit boolean thinking switch required')
        if family=='deepseek' and g[key] not in ('enabled','disabled'):raise PermissionError('Explicit thinking switch required')
    return deepcopy(profile)

def generation(profile,temperature=None):
    g=deepcopy(profile['generation'])
    if temperature is not None:
        if profile['family']=='claude':raise ValueError('Sonnet 5.5 does not accept temperature')
        if type(temperature) not in (int,float) or not math.isfinite(temperature) or not 0<=temperature<=2:
            raise ValueError('Invalid temperature')
        g['temperature']=temperature
    if profile['family']=='deepseek' and g['thinking_type']=='enabled':g.pop('temperature')
    return g

def request_payload(profile,messages,limit,temperature=None):
    profile=validate_profile(profile);g=generation(profile,temperature)
    if type(limit) is not int or not 1<=limit<=2048:raise PermissionError('Backbone pilot output bound exceeded')
    if not isinstance(messages,list) or not messages:raise ValueError('Nonempty text messages required')
    for item in messages:
        if (not isinstance(item,dict) or set(item)!={'role','content'} or item['role'] not in ('system','user','assistant')
                or not isinstance(item['content'],str)):raise ValueError('Only public text messages supported')
    if profile['family']=='claude':
        system=[];conversation=[]
        for item in messages:
            if item['role']=='system':
                if conversation:raise ValueError('System instructions must precede conversation')
                system.append(item['content'])
            else:conversation.append(deepcopy(item))
        if not conversation or conversation[0]['role']!='user':raise ValueError('Claude conversation must start with user')
        body={'model':profile['model'],'messages':conversation,'max_tokens':limit,'stream':False,
            'thinking':{'type':g['thinking_type']},'output_config':{'effort':g['effort']}}
        if system:body['system']='\n\n'.join(system)
        return body
    body={'model':profile['model'],'messages':deepcopy(messages),'max_tokens':limit,'stream':False}
    if 'temperature' in g:body['temperature']=g['temperature']
    if profile['family']=='qwen':body['chat_template_kwargs']={'enable_thinking':g['enable_thinking']}
    else:body['thinking']={'type':g['thinking_type']}
    return body

def decode_response(profile,data):
    """Keep original provider body; normalize only its text and usage envelope."""
    errors=[]
    if not isinstance(data,dict):data={'invalid_root_raw':data}
    reported=data.get('model')
    if reported not in profile['reported_model_ids']:errors.append('provider_model_identity_mismatch')
    raw_usage=data.get('usage');usage=None;text=''
    if profile['family']=='claude':
        if data.get('stop_reason')!='end_turn':errors.append('incomplete_or_nontext_stop')
        blocks=data.get('content')
        allowed={'text'} if profile['generation']['thinking_type']=='between_tools' else {'text','thinking','redacted_thinking'}
        if not isinstance(blocks,list) or any(not isinstance(v,dict) or not isinstance(v.get('type'),str) or v['type'] not in allowed for v in blocks):
            errors.append('unexpected_content_blocks')
        else:
            chunks=[v.get('text') for v in blocks if v['type']=='text']
            if all(isinstance(v,str) for v in chunks):text=''.join(chunks)
            else:errors.append('invalid_text_block')
        if isinstance(raw_usage,dict):
            fields=['input_tokens','output_tokens','cache_read_input_tokens','cache_creation_input_tokens']
            n={k:raw_usage.get(k,0) for k in fields}
            if {'input_tokens','output_tokens'}<=raw_usage.keys() and all(type(v) is int and v>=0 for v in n.values()):
                prompt=n['input_tokens']+n['cache_read_input_tokens']+n['cache_creation_input_tokens']
                usage=SimpleNamespace(prompt_tokens=prompt,completion_tokens=n['output_tokens'],total_tokens=prompt+n['output_tokens'],
                    prompt_tokens_details=SimpleNamespace(cached_tokens=n['cache_read_input_tokens']))
    else:
        choices=data.get('choices');choice=choices[0] if isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict) else {}
        if choice.get('finish_reason')!='stop':errors.append('incomplete_or_nontext_stop')
        message=choice.get('message') or {}
        if not isinstance(message,dict):message={}
        text=message.get('content')
        if message.get('tool_calls') or message.get('function_call') or message.get('refusal'):errors.append('unexpected_tool_or_refusal')
        disabled=(profile['family']=='qwen' and not profile['generation']['enable_thinking'] or
            profile['family']=='deepseek' and profile['generation']['thinking_type']=='disabled')
        details=(raw_usage or {}).get('completion_tokens_details',{}) if isinstance(raw_usage,dict) else {}
        if disabled and (message.get('reasoning_content') or message.get('reasoning') or isinstance(details,dict) and details.get('reasoning_tokens',0)):
            errors.append('thinking_returned_with_nonthinking_policy')
        if isinstance(raw_usage,dict):
            fields=['prompt_tokens','completion_tokens','total_tokens']
            if all(type(raw_usage.get(k)) is int and raw_usage[k]>=0 for k in fields) and raw_usage['total_tokens']==raw_usage['prompt_tokens']+raw_usage['completion_tokens']:
                prompt_details=raw_usage.get('prompt_tokens_details') or {}
                cached=prompt_details.get('cached_tokens',0) if isinstance(prompt_details,dict) else None
                if type(cached) is int and 0<=cached<=raw_usage['prompt_tokens']:
                    usage=SimpleNamespace(**{k:raw_usage[k] for k in fields},prompt_tokens_details=SimpleNamespace(cached_tokens=cached))
    if usage is None:errors.append('provider_usage_missing_or_invalid')
    if not isinstance(text,str) or not text.strip():errors.append('empty_provider_text')
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=usage,reported_model=reported,protocol_error=','.join(errors) if errors else None,raw_response=data)

def send_request(model,profile,payload):
    if profile['transport']=='openai_chat':
        kwargs=deepcopy(payload)
        extra={k:kwargs.pop(k) for k in ('thinking','chat_template_kwargs') if k in kwargs}
        if extra:kwargs['extra_body']=extra
        response=model.client.chat.completions.create(**kwargs)
        data=response.model_dump(mode='json') if hasattr(response,'model_dump') else json.loads(response.model_dump_json())
    else:
        native=model.anthropic_client
        try:
            response=native.client.post(native.base_url+'/v1/messages',json=payload,
                headers={'x-api-key':native._api_key,'Authorization':'Bearer '+native._api_key,
                    'anthropic-version':'2023-06-01','Content-Type':'application/json'})
        except httpx.TimeoutException as exc:raise APITimeoutError(request=exc.request) from exc
        except httpx.RequestError as exc:
            raise APIConnectionError(message='Native transport failed ('+type(exc).__name__+')',request=exc.request) from exc
        if not 200<=response.status_code<300:
            try:body=response.json()
            except ValueError:body={'error':'non-JSON provider error'}
            raise APIStatusError('Native backbone request failed',response=response,body=body)
        try:data=response.json()
        except ValueError:data={'invalid_json_raw':response.text}
    return decode_response(profile,data)
