"""Single-process handoff of a signed fixture evaluator; no SDK construction here."""
from contextlib import closing, contextmanager
import gzip
import json
import os
import sqlite3
import time

from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from scripts import g6_dev05_evaluator_owner as ev
from scripts.g6_dev05_evaluator_owner import handoff, owner

TRANSFER = "disclosed-evaluation-transfer.json"


def envelope(a, data):
    return ev.Receipt(a, *(bytes.fromhex(data[k]) for k in ("evaluator_key", "delegation_signature", "signature")))


def node(path):
    owner.require(path == path.resolve() and path.is_file(), "missing or redirected score database")
    st = path.stat()
    return [st.st_dev, st.st_ino]


def journal(root, run_id, identity):
    path = root/"evaluation/scores.sqlite"
    file_id = node(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        bodies = [json.loads(row[0]) for row in db.execute("SELECT body FROM owner")]
        owner.require(bodies == [dict(schema_version="executed_evaluation_v1", run_id=run_id,
                                      target_identity=identity)], "score database owner changed")
        counts = dict(db.execute("SELECT episode_id,count(*) FROM receipts GROUP BY episode_id"))
    return file_id, counts


class OpenedEvaluation:
    def __init__(self, owned, probe, cfg, targets, receipt, slot):
        runner = owner.routing.select(owner.routing.SCOPE,slot).runner_type()
        self._pair = runner.open_disclosed_evaluation(owned, cfg, targets, receipt, probe=probe)
        self._owned = owned
        self._probe = probe
        self._cfg = content_hash(cfg)
        self._identity = self._pair[1].owner["target_identity"]
        self._node, counts = journal(owned.path, owned.run_id, self._identity)
        owner.require(not counts, "fixture database must start empty")
        self._claim = owner.digest(owner.receipt.read(owned.path/ev.CLAIM))

    def take(self, owned, probe, cfg, targets):
        owner.require(self._pair is not None and owned is self._owned and owned._lock is not None and
                      not owned._lock.closed and probe is self._probe and
                      content_hash(cfg) == self._cfg and self._identity == content_hash(dict(
                          targets=targets, program=cfg["feedback_program"])), "foreign or reused evaluator handoff")
        root = owned.path
        current, counts = journal(root, owned.run_id, self._identity)
        owner.require(current == self._node and not counts and
                      owner.digest(owner.receipt.read(root/ev.CLAIM)) == self._claim, "changed evaluator before handoff")
        owner.new_file(root/TRANSFER, owner.encode(dict(run_id=owned.run_id, claim_sha256=self._claim,
                       target_identity=self._identity, database_node=current)))
        pair, self._pair = self._pair, None
        return pair


@contextmanager
def prepare(probe, run, cfg, slot, deadline):
    from tests.g6_disclosed_full_runner import public_goal
    a, root, sid = probe.anchors, run.path, slot["slot_id"]
    targets = public_goal(cfg["users"][0])
    _, body = ev.expectation(a, run, cfg, targets, probe=probe)
    atomic_json(a.plan.with_name(sid+".evaluator-request.json"), body)
    response = a.plan.with_name(sid+".evaluator-response.json")
    while not response.exists():
        handoff.before(deadline)
        time.sleep(.05)
    handoff.before(deadline)
    receipt = envelope(a, json.loads(owner.receipt.read(response)))
    opened = OpenedEvaluation(run,probe,cfg,targets,receipt,slot)
    # Hold the original inode through export; unlink/recreate cannot quietly recycle it.
    with (root/"evaluation/scores.sqlite").open("rb") as handle:
        st = os.fstat(handle.fileno())
        owner.require([st.st_dev,st.st_ino] == opened._node, "changed database before handoff")
        yield opened


def replay_frozen_receipts(database, trajectory, user, targets):
    """Read-only replay of the online 15-frame scores, distinct from the two report windows."""
    frames = []
    with gzip.open(trajectory,"rt") as trace:
        for index, line in enumerate(trace):
            row = json.loads(line)
            owner.require(row["source_frame"] == index, "unordered exported outcomes")
            if index >= 600:
                owner.require(row["episode_id"] == "episode:2", "foreign frozen episode")
                frames.append(row["execution"])
    owner.require(len(frames) == 300, "incomplete disclosed frozen phase")
    scorer = ControlledEvaluator(targets,program="P1")
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as db:
        rows = db.execute("SELECT decision_id,user_id,source_time,body,body_hash FROM receipts "
                          "WHERE episode_id='episode:2' ORDER BY source_time").fetchall()
    starts = range(0,len(frames)-15+1,5)
    owner.require(len(rows) == len(starts), "missing or extra frozen online receipts")
    for offset,(decision,uid,clock,raw,digest) in zip(starts,rows,strict=True):
        body = json.loads(raw)
        expected = scorer.score(user,frames[offset:offset+15],required_frames=15)
        owner.require(content_hash(body) == digest and body["user_id"] == uid == user and
                      body["decision_id"] == decision == f"episode:2:frame:{600+offset}" and
                      body["episode_id"] == "episode:2" and
                      body["scored_at_time_s"] == body["window_end_time_s"] == clock == (615+offset)/5 and
                      body["score"] == expected, "frozen online score differs from signed target replay")
    return len(rows)


def verify_export(probe, root, cfg, targets, score):
    a = probe.anchors
    raw = owner.receipt.read(root/ev.CLAIM)
    claim = json.loads(raw)
    _, expected = ev.public_request(a, cfg, targets, root, probe=probe)
    owner.require(claim["body"] == expected, "exported evaluator claim drift")
    ev.verify_receipt(envelope(a,claim), expected)
    run_id, identity = expected["run_id"], expected["target_identity"]
    file_id, counts = journal(root, run_id, identity)
    transfer = json.loads(owner.receipt.read(root/TRANSFER))
    owner.require(transfer == dict(run_id=run_id, target_identity=identity, database_node=file_id,
                                   claim_sha256=owner.digest(raw)), "different database or evaluator claim at export")
    owner.require((score["run_id"], score["target_identity"], score["evaluation_context"]) ==
                  (run_id, identity, expected["context"]) and set(counts) == {"episode:0","episode:1","episode:2"},
                  "frozen score or phase receipts do not match the accepted evaluator")
    replayed = replay_frozen_receipts(root/"evaluation/scores.sqlite",root/"trajectory.jsonl.gz",
                                      expected["user"],targets)
    return dict(transfer, evaluation_context=expected["context"], score_receipts_by_episode=counts,
                frozen_online_scores_replayed=replayed,
                frozen_score_sha256=content_hash(score))
