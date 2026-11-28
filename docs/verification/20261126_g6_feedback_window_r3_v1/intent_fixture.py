"""Two offline runner executions differing only in the expiry of an explicit temporary intent."""
import json
from pathlib import Path
import sys
import tempfile
from replay import HERE, branch, compare, content_hash, gzip, metric

from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_runner import ExecutionRunner
from responsivegpt.application.effective_snapshot import materialize
from responsivegpt.domain.preference_state import SCHEMA_VERSION
from responsivegpt.application.g6_matched_controls import FEEDBACK_QUERY_INDICES

USER = "r3-public-synthetic"
START = 60
INITIAL = dict(ego_speed_mps=20., lead_speed_mps=20., gap_m=85., previous_accel_mps2=0.)
TARGETS = {USER:dict(progress_speed_mps=24., following_margin_s=3., comfort_jerk_mps3=1.5)}


class IntentFixture(ExecutionRunner):
    def _deliver(self, now):
        super()._deliver(now)
        writer = self.session.committer
        if self.frame == 41:
            event = dict(schema_version=SCHEMA_VERSION, feedback_id="fixture:temp", user_id=USER,
                         target_decision_id="episode:0:frame:0", observed_at_time_s=8., arrived_at_time_s=now,
                         source="controlled_simulation",kind="explicit_preference",scope="temporary",
                         dimension="progress_speed_mps",direction=1,expires_at_time_s=self.expiry,
                         raw_text="temporary progress request")
            self.temp_delivery = self.session.submit_queued_feedback(USER,event,now_s=now,context_group_id=self.env.context_group_id)
        if self.frame == START:
            with writer.store.connection() as db:
                self.long_term = writer.store.load(USER,db)
                self.start_intents = [json.loads(row[0]) for row in db.execute("SELECT body FROM intents WHERE user_id=?", (USER,))]
                self.intent_version = db.execute("SELECT intent_version FROM profiles WHERE user_id=?", (USER,)).fetchone()[0]


def execute(root, expiry):
    config = execution_config(users=[USER], programs=["constant"], initial=INITIAL, max_frames=77)
    runner = IntentFixture(root,config,TARGETS)
    runner.expiry = expiry
    original = runner.evaluator.feedback
    runner.evaluator.feedback = lambda **kw: original(**kw) if kw["query_index"] in FEEDBACK_QUERY_INDICES else None
    try:
        summary = runner.run()
        assert summary["technical_complete"]
        long_term = runner.long_term
        intents = runner.start_intents
        assert len(intents)==1 and intents[0]["expires_at_time_s"] == expiry
        assert long_term.version == runner.session.committer.store.load(USER).version
        event = runner.session.committer.store.feedback(USER, "P1:episode:0:frame:60")
        assert event and json.loads(event["body"])["scope"]=="persistent"
        assert json.loads(event["body"])["direction"] != 0
        temp_record = runner.session.committer.store.feedback(USER,"fixture:temp")
        assert temp_record["status"] in ("committed","expired") and temp_record["consumed_version"] == long_term.version
        with gzip.open(root/"trajectory.jsonl.gz", "rt") as trace:
            window = [r for r in map(json.loads,trace) if START <= r["source_frame"] < START+15]
        first = window[0]["execution"]["effective_snapshot"]
        schedule = [materialize(long_term,intents,intent_version=runner.intent_version,source_time_s=row["source_frame"]/5,
                                context_group_id=first["context_group_id"]).values for row in window]
        assert [r["execution"]["effective_snapshot"]["values"] for r in window] == schedule
        assert len({r["execution"]["effective_snapshot"]["profile_version"] for r in window}) == 1
        comparisons = {name:compare(window,branch(window,"constant",INITIAL,values)) for name, values in
                       [("fixed_effective",first["values"]),("fixed_persistent",long_term.values),("clock_composed",schedule)]}
        assert not comparisons["clock_composed"]["mismatches"]
        return dict(expiry_s=expiry, window_frames=[60,75], source_profile=long_term.to_dict(), start_intents=intents,
                    temporary_delivery=runner.temp_delivery, target_event=json.loads(event["body"]),v1_feedback_reason=event["reason"],
                    native_fixture_attempts=summary["cost"]["total_attempts"] if "total_attempts" in summary["cost"] else summary["cost"].get("attempts"),
                    comparisons=comparisons, factual_frames=[dict(source_frame=r["source_frame"], state=r["execution"]["outcome"],
                    effective_snapshot=r["execution"]["effective_snapshot"], bias=r["execution"]["bias_mps2"],
                    candidate=r["execution"]["controller"]["candidate_accel_mps2"], final=r["execution"]["controller"]["final_accel_mps2"],
                    risk=r["execution"]["risk"]) for r in window])
    finally:
        runner.close()


if __name__ == "__main__":
    import socket
    def deny(*args, **kwargs):
        raise AssertionError("Offline fixture attempted network")
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
    with tempfile.TemporaryDirectory() as tmp:
        cases = {name:execute(Path(tmp)/name,expiry) for name,expiry in [("covers_window",16.),("expires_in_window",13.)]}
    print(json.dumps(cases,indent=2,allow_nan=False))
