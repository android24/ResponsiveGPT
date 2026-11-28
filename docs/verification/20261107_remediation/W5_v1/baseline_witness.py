import json,hashlib,sys
from pathlib import Path
from types import SimpleNamespace
from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
from responsivegpt.infrastructure.profile_loader import materialize_profile_for_scene
profile={'global':{'risk_sensitivity':.55,'safety_weight':.6,'efficiency_weight':.4},'scenario_bias':{'highD':{'risk_sensitivity':.2}}}
trig=SimpleNamespace(activated=True,target_layer='global',trigger_type='risk_threshold',action='increase_safety_weight',action_value=.1,score=1.)
risk=LayeredProfileLearner().apply(profile,[trig],{}, {})
tuning=LayeredProfileLearner().apply(profile,[],{}, {'tuning_suggestion':{'risk_sensitivity':.9}})
effective=materialize_profile_for_scene(profile,SimpleNamespace(scene_type='highD',event_type=None))
module=sys.modules[LayeredProfileLearner.__module__].__file__
result={'source_path':module,'source_sha256':hashlib.sha256(Path(module).read_bytes()).hexdigest(),
        'initial':profile,'risk_changes_preference':risk['global']!=profile['global'],
        'model_self_tuning':tuning['global']!=profile['global'],'effective_risk_sensitivity':effective['global']['risk_sensitivity'],
        'overlay_hides_learning':effective['global']['risk_sensitivity']!=.55,'risk_result':risk,'tuning_result':tuning}
Path(sys.argv[1]).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
