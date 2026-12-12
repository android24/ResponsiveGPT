"""Single-run experimental write gate. This module receives no evaluator targets."""
from responsivegpt.domain.preference_state import content_hash

SLOTS=(0,60,120,180,300,360,420,480)


class Confirmation:
    def __init__(self, run_id):
        self.run_id=run_id
        self.request=None
        self.answer=None

    def arm(self,user,version,profile_hash,dimension,delta,ids,now):
        if self.request is None:
            self.request=dict(run_id=self.run_id,user=user,version=version,profile_hash=profile_hash,
                              dimension=dimension,sign=1 if delta>0 else -1,evidence=sorted(ids),
                              at_s=now,slot=next((s for s in SLOTS if s/5>now),None))

    def due(self,start,snapshot):
        r=self.request
        return bool(r and self.answer is None and start in SLOTS and start==r["slot"]
                    and snapshot["user_id"]==r["user"] and snapshot["profile_version"]==r["version"]
                    and snapshot["profile_hash"]==r["profile_hash"])

    def attest(self,start,snapshot,event):
        if not self.due(start,snapshot) or event["user_id"]!=self.request["user"] or (
                event["dimension"]!=self.request["dimension"] or event["kind"]!="explicit_preference"
                or event["scope"]!="persistent" or event["source"]!="controlled_simulation"
                or event["direction"] not in (-1,0,1) or event["observed_at_time_s"]!=(start+15)/5
                or event["arrived_at_time_s"]!=(start+16)/5
                or event["target_decision_id"]!=f"episode:{start//300}:frame:{start}"
                or event["feedback_id"]!="P2:"+event["target_decision_id"]):
            raise ValueError("unbound clarification")
        self.answer=dict(slot=start,id=event["feedback_id"],digest=content_hash(event),sign=event["direction"])

    def permits(self,user,version,profile_hash,ids,row_hash,dim,delta,now):
        a,r=self.answer,self.request
        return bool(a and r and now<120 and now>=(a["slot"]+16)/5 and user==r["user"]
                    and version==r["version"] and profile_hash==r["profile_hash"] and ids==[a["id"]]
                    and row_hash==a["digest"] and dim==r["dimension"] and a["sign"]==r["sign"]
                    and delta*a["sign"]>0)


def bind(writer,gate):
    # Preserve the native qualification, ownership, consensus and step bounds.
    native=writer._allowed
    def allowed(db,user,ids,now):
        decision,reason=native(db,user,ids,now)
        if not decision or decision["scope"]!="persistent":
            return decision,reason
        state=writer.store.load(user,db)
        row=db.execute("SELECT body_hash,body FROM feedback WHERE user_id=? AND feedback_id=?",
                       (user,ids[0])).fetchone()
        import json
        kind=json.loads(row["body"])["kind"]
        if kind=="behavior_comparison":
            gate.arm(user,state.version,state.content_hash,decision["dimension"],decision["delta"],ids,now)
            return None,"long_term_setting_not_confirmed"
        if kind=="explicit_preference" and gate.permits(user,state.version,state.content_hash,ids,row["body_hash"],
                                                        decision["dimension"],decision["delta"],now):
            return decision,reason
        return None,"clarification_does_not_authorize_write"
    writer._allowed=allowed
