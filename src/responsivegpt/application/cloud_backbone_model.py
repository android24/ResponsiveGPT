"""Manifest-bound cloud codecs on the existing durable chat lifecycle."""
from copy import deepcopy
from .cloud_pilot import CloudChatModel
from ..infrastructure.cloud_backbone import validate_profile,generation,request_payload,send_request

class ProfiledCloudChatModel(CloudChatModel):
    def __init__(self,*,backbone_profile,**kwargs):
        self._backbone_profile=validate_profile(backbone_profile)
        if (kwargs.get('primary_model')!=self._backbone_profile['model']
                or kwargs.get('transport','openai_chat')!=self._backbone_profile['transport']):
            raise PermissionError('Explicit backbone and transport must agree')
        if kwargs.get('fallback_model') or kwargs.get('max_retries',0):raise PermissionError('Backbone calls cannot retry or fall back')
        super().__init__(**kwargs)

    def call_identity(self,*,temperature=None,max_completion_tokens=None):
        identity=super().call_identity(temperature=temperature,max_completion_tokens=max_completion_tokens)
        identity['generation_by_model']={self.primary_model:generation(self._backbone_profile,temperature)}
        identity['backbone_profile']=deepcopy(self._backbone_profile)
        identity['wire_contract']='manifest_backbone_payload_v1'
        return identity

    def _request_kwargs(self,model,messages,limit,temperature):
        if model!=self._backbone_profile['model']:raise PermissionError('Backbone model cannot change during execution')
        return request_payload(self._backbone_profile,messages,limit,temperature)

    def _send_request(self,kwargs):
        return send_request(self,self._backbone_profile,kwargs)
