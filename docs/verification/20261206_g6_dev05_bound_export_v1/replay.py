"""Check portable disclosed evidence. Filesystem inode continuity was checked on the source host."""
import json
from pathlib import Path
import sys

from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts import g6_dev05_bound_evaluation as binding
from scripts.report_g6_frozen_preference import slot_report


def replay(root):
    read = lambda name: json.loads((root/name).read_bytes())
    ev = binding.ev
    trust = json.loads(Path(__file__).with_name("fixture-public-witness.json").read_bytes())
    claim = read(ev.CLAIM)
    body = claim["body"]
    h = bytes.fromhex
    delegation = h(trust["delegation_message"])
    ev.owner.check_signature(h(trust["authority_key"]),delegation,h(claim["delegation_signature"]))
    ev.owner.check_signature(h(claim["evaluator_key"]),ev.message(body),h(claim["signature"]))
    prefix = ev.DOMAIN+b"delegate\x00"
    assert delegation.startswith(prefix)
    grant = json.loads(delegation[len(prefix):])
    assert (grant["draw"],grant["release"],grant["grant"],grant["evaluator_key"],grant["goals"][body["unit"]]) == (
        body["draw"],body["release"],body["grant"],claim["evaluator_key"],body["fixture_commitment"])
    assert body["draw"] == ev.review.prepared.RECEIPT and body["purpose"] == "disclosed_evaluator_only"
    score = slot_report(root)
    assert score == read("disclosed-score.json") and not score["integrity_errors"]
    signed = read("disclosed-bound-export.json")
    transfer = read(binding.TRANSFER)
    assert all(signed[k]==v for k,v in transfer.items())
    assert signed["claim_sha256"] == ev.owner.digest((root/ev.CLAIM).read_bytes())
    assert body["marker_sha256"] == ev.owner.digest((root/"run_identity.json").read_bytes())
    assert (score["run_id"],score["evaluation_context"],score["target_identity"]) == (
        body["run_id"],body["context"],body["target_identity"]) == (
        signed["run_id"],signed["evaluation_context"],signed["target_identity"])
    assert signed["frozen_score_sha256"] == binding.content_hash(score)
    db = root/"evaluation/scores.sqlite"
    _, counts = binding.journal(root,body["run_id"],body["target_identity"])
    goal = read("evaluation/targets.json")["targets"]
    assert ev.evaluator_identity(body["unit"],ev.GOALS[body["unit"]],unit=body["unit"],user=body["user"],
                                 targets=goal) == body["target_identity"]
    n = binding.replay_frozen_receipts(db,root/"trajectory.jsonl.gz",body["user"],goal)
    assert n == signed["frozen_online_scores_replayed"] and counts == signed["score_receipts_by_episode"]
    capsule = read("freeze-capsule.json")
    assert capsule["run_id"] == body["run_id"] and capsule["source_frame"] == 600
    return dict(slot=body["slot"],run_id=body["run_id"],target_identity=body["target_identity"],
                online_receipts=counts,frozen_online_scores_replayed=n,
                report_windows=[w["status"] for w in score["windows"]],
                frozen_frames=score["safety"]["observed_frames"],score_status=score["status"],
                research_slots=0,external_requests=0)


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(replay(Path(sys.argv[1]).resolve()),indent=2,sort_keys=True))
