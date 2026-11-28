"""Execute with either the saved baseline or current source on PYTHONPATH."""
import copy
import json
import socket
from types import SimpleNamespace
def deny(*args,**kwargs):raise AssertionError('Witness is offline')
socket.socket.connect=deny
socket.create_connection=deny
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
from responsivegpt.application.trigger_manager import TriggerManager
from responsivegpt.domain.models import SceneState
from responsivegpt.infrastructure.profile_repo import default_profile

class Repo:
    def __init__(self):self.value=default_profile();self.saves=0
    def load(self):return copy.deepcopy(self.value)
    def save(self,p):self.value=copy.deepcopy(p);self.saves+=1
repo=Repo();before=repo.load()
chat=SimpleNamespace(complete_json=lambda *args:{'risk_level':'high','is_potential_violation':True,
    'recommended_action':'decelerate','confidence':.8,'tuning_suggestion':{'risk_sensitivity':1}})
service=ResponsiveGPTService(None,chat,repo,TriggerManager(),LayeredProfileLearner())
scene=SceneState('highD',20,1,False,9999,'none',False,lead_speed_mps=10,frame_index=0)
service.step(scene,'aggressive','unsafe',allow_profile_update=False)
print(json.dumps({'source_file':__import__('inspect').getfile(ResponsiveGPTService),
    'stored_profile_changed':before!=repo.value,'save_calls':repo.saves,'before':before,'after':repo.value}))
