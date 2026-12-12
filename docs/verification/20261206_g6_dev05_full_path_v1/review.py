"""Reconcile the retained, public fixture trace and feedback without starting a runner."""
import json
from pathlib import Path
import sys

from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts.g6_dev05_sdk_supervisor import connection
from tests.g6_disclosed_full_runner import read, verify_result


def review(root):
    marker=read(root,"run_identity.json")
    score=verify_result(root,marker["run_id"],marker["identity_hash"])
    capsule=read(root,"freeze-capsule.json")
    with connection(root/"evaluation/scores.sqlite") as ev, connection(root/"preferences.sqlite") as pref:
        deliveries=ev.execute("SELECT feedback_id,arrived_at,result FROM deliveries ORDER BY arrived_at").fetchall()
        consumed=[k for k,t,r in deliveries if t<120 and json.loads(r)["status"] in ("queued","held")]
        withheld=[k for k,t,r in deliveries if t>=120 and json.loads(r)==
                  {"persistent_changed":False,"status":"withheld_frozen_evaluation"}]
        known={r[0] for r in pref.execute("SELECT feedback_id FROM feedback")}
        if not (known==set(consumed)==set(capsule["feedback_ids"]) and not known.intersection(withheld)
                and len(deliveries)==len(consumed)+len(withheld)):
            raise ValueError("evaluation feedback crossed the adaptation boundary")
        versions=[dict(version=v,values=json.loads(b)) for v,b in pref.execute("SELECT version,body FROM versions ORDER BY version")]
        if versions[-1]!=dict(version=capsule["state"]["version"],values=capsule["state"]["values"]):
            raise ValueError("preference history differs from frozen state")
        actions=dict(pref.execute("SELECT action,count(*) FROM audits GROUP BY action"))
    with connection(root/"requests.sqlite") as requests:
        calls=dict(requests.execute("SELECT context,count(*) FROM attempts GROUP BY context"))
    return dict(scope="public fixture only",run_id=marker["run_id"],research_units=0,paid_calls=0,
                adaptation_frames=600,frozen_frames=score["safety"]["observed_frames"],delivered=len(consumed),
                withheld=len(withheld),versions=versions,actions=actions,local_attempts=calls,
                window_status=[w["status"] for w in score["windows"]],score_status=score["status"],
                fixture_loss=score["preference_loss"],input_sha256=score["input_sha256"])


if __name__=="__main__":
    sys.addaudithook(guard)
    print(json.dumps(review(Path(sys.argv[1]).resolve()),indent=2,sort_keys=True))
