"""Outcome-only channel for the disconnected DEV-05 frame-loop check. No research release."""
from collections import deque
import json
import sqlite3
import time

from responsivegpt.application.g6_matched_controls import FEEDBACK_QUERY_INDICES
from responsivegpt.domain.feedback import FeedbackEvent
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.preference_fixed_windows import _physical_row
from responsivegpt.infrastructure.evaluation_store import EvaluationStore
from responsivegpt.infrastructure.execution_store import unpack_body
from scripts import g6_dev05_research_evaluator as ev
from scripts.report_g6_frozen_preference import report_phase

owner, require = ev.owner, ev.require
DOMAIN = b"ResponsiveGPT/DEV05/substitute-frame-loop/v1\x00"
# Only the two public test substitutes. Neither real first-draw commitment is eligible.
SUBSTITUTES = {
    "dev05-offline-20261206-01": "bc0a843e17795061ea18478313ebe87aaa54f3276b598c4e8329179968b98b0b",
    "dev05-offline-20261206-02": "d0ac0fd24866d4074a6e97c68552081803de825c0e1231d53edfef85a10aa027",
}
ARRIVALS = {offset + q * 5 + 16 for offset in (0, 300) for q in FEEDBACK_QUERY_INDICES}


def permit(body):
    require(body["purpose"] == "verify_research_evaluator_no_dispatch" and
            body["unit"] in SUBSTITUTES and SUBSTITUTES[body["unit"]] == body["commitment"],
            "not a substitute-only opening")
    return DOMAIN + b"local-loop\x00" + owner.encode(body)


def receive(pipe, deadline):
    left = deadline - time.monotonic()
    if left <= 0 or not pipe.poll(left):
        raise TimeoutError("offline evaluation deadline")
    data = json.loads(pipe.recv_bytes(16384))
    if time.monotonic() >= deadline:
        raise TimeoutError("offline evaluation deadline")
    return data


def signed(key, body):
    return dict(body=body, signature=key.sign(DOMAIN + owner.encode(body)).hex())


def verify(key, packet):
    require(set(packet) == {"body", "signature"}, "invalid evaluator envelope")
    owner.check_signature(key, DOMAIN + owner.encode(packet["body"]), bytes.fromhex(packet["signature"]))
    return packet["body"]


class Channel:
    """Learner port. The only variable content accepted during learning is a validated P1 direction."""
    def __init__(self, anchors, owned, delegation, attestation, endorsement, rx, tx, deadline):
        self.root, self.run = owned.path, owned.run_id
        self.key, self.rx, self.tx = delegation.public_key, rx, tx
        self.deadline = min(deadline, time.monotonic() + json.loads(anchors.grant)["expires_at"] - time.time())
        body = ev._challenge(anchors, self.root, delegation)
        owner.check_signature(anchors.authority_key, permit(body), endorsement)
        ev.verify_once(anchors, owned, delegation, attestation)
        self._start_clock(body["user"])

    def _start_clock(self, user):
        self.uid = user
        self.frame = 0
        self.clock_marks = {}
        self.arrivals = []
        self.polls = set()

    def exchange(self, op):
        request = dict(run=self.run, frame=self.frame, op=op)
        if time.monotonic() >= self.deadline:
            raise TimeoutError("offline evaluation deadline")
        self.tx.send_bytes(owner.encode(request))
        result = verify(self.key, receive(self.rx, self.deadline))
        require(set(result) == {*request, "value"} and all(result[k] == v for k,v in request.items()),
                "foreign evaluator response")
        return result["value"]

    def appended(self, frame):
        require(frame == self.frame and frame < 900, "learner clock mismatch")
        require(self.exchange("outcome") is None, "unexpected score in learner response")
        self.frame += 1

    def due(self, user, now):
        require(now == self.frame / 5 and user == self.uid, "foreign feedback clock")
        if self.frame not in ARRIVALS:
            return []
        require(self.frame not in self.polls, "repeated feedback poll")
        self.polls.add(self.frame)
        raw = self.exchange("feedback")
        if raw is None:
            return []
        event = FeedbackEvent.parse(raw)
        start = self.frame - 16
        did = f"episode:{start//300}:frame:{start}"
        require(event.target_decision_id == did and event.feedback_id == "P1:" + did and
                event.source == "controlled_simulation" and event.user_id == user and
                event.kind == "behavior_comparison" and event.scope == "persistent" and
                event.expires_at_time_s is None and event.observed_at_time_s == (start+15)/5 and
                event.arrived_at_time_s == now and event.raw_text == "controlled P1 signed feedback" and
                did in self.clock_marks, "unexpected P1 feedback")
        self.arrivals.append(dict(frame=self.frame, feedback_id=event.feedback_id))
        return [event.to_dict()]

    def get(self, did):
        return self.clock_marks[did]

    def delivered(self, fid, result):
        require(self.arrivals[-1] == dict(frame=self.frame, feedback_id=fid), "foreign delivered feedback")
        self.arrivals[-1]["result"] = result["status"]

    def finish(self):
        require(self.frame == 900 and self.polls == ARRIVALS, "incomplete frame loop")
        digest = self.exchange("finish")
        require(isinstance(digest, str) and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest),
                "invalid owner export digest")
        return digest


def serve(anchors, root, delegation, resolve_substitute, key, inbox, outbox, private, deadline):
    """Evaluator process only. The learner sends frame indices, never proposed outcomes or scoring targets."""
    body = ev._challenge(anchors, root, delegation)
    msg = permit(body)
    user = body["user"]
    goals = {user:dict(resolve_substitute(body["unit"]))}
    opened = ev.open_on_owner(anchors, root, delegation, lambda _: goals)
    outbox.send_bytes(owner.encode(key.sign(opened.attestation).hex()))
    endorsement = bytes.fromhex(receive(inbox, deadline))
    owner.check_signature(anchors.authority_key, msg, endorsement)
    claim = json.loads(owner.receipt.read(root/ev.CLAIM))
    require(claim["body"] == body and bytes.fromhex(claim["evaluator_key"]) == delegation.public_key,
            "foreign consumed opening")
    serve_opened(root, body, goals, opened.evaluator, key, inbox, outbox, private, deadline)


def serve_opened(root, body, goals, evaluator, key, inbox, outbox, private, deadline):
    """Shared owner-side outcome loop. No resolver, score or coordinates cross the pipe."""
    user = body["user"]
    require(private == private.resolve() and not private.is_relative_to(root) and not root.is_relative_to(private),
            "scores must be outside learner storage")
    private.mkdir(mode=0o700, parents=True, exist_ok=False)
    store = EvaluationStore(private/"scores.sqlite", run_id=body["run_id"],
                            target_identity=content_hash(dict(targets=goals, program="P1")), create=True)
    window = deque(maxlen=15)
    frozen, pending = [], {}
    frame, withheld, chain = 0, 0, ""
    journal = None
    try:
        while True:
            req = receive(inbox, deadline)
            require(set(req) == {"op","run","frame"} and req["run"] == body["run_id"] and
                    type(req["frame"]) is int and req["frame"] == frame, "foreign or repeated frame")
            value = None
            if req["op"] == "feedback":
                require(frame in ARRIVALS and frame in pending, "early or repeated P1 poll")
                value = pending.pop(frame)
            elif req["op"] == "outcome":
                require(frame < 900 and frame not in pending, "out-of-order outcome")
                if journal is None:
                    path = root/"execution.sqlite"
                    require(path == path.resolve(), "redirected execution journal")
                    journal = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
                    ids = [json.loads(r[0]) for r in journal.execute("SELECT body FROM owner")]
                    require(len(ids) == 1 and (ids[0]["run_id"], ids[0]["identity_hash"]) ==
                            (body["run_id"], body["run_identity"]), "foreign execution journal")
                saved = journal.execute("SELECT body,body_hash FROM phases WHERE frame_id=? AND phase='outcome'",
                                        (frame,)).fetchone()
                require(saved is not None, "outcome not executed")
                row = unpack_body(saved[0])
                episode = f"episode:{frame//300}"
                ex = row["execution"]
                obs = _physical_row(ex, user)
                require(content_hash(row) == saved[1] and obs.source_frame == frame and
                        row["episode_id"] == ex["outcome"]["episode_id"] == episode and
                        ex["outcome"]["before"]["local_frame"] == frame % 300, "outcome identity drift")
                chain = content_hash([chain, frame, saved[1]])
                if frame % 300 == 0:
                    window.clear()
                window.append(ex)
                if frame >= 600:
                    frozen.append(dict(source_frame=frame, **row))
                start = frame - 14
                if len(window) == 15 and start % 5 == 0:
                    did = f"{episode}:frame:{start}"
                    score = evaluator.score(user, window, required_frames=15)
                    closed = (frame+1)/5
                    event = None
                    if (start % 300)//5 in FEEDBACK_QUERY_INDICES:
                        event = evaluator.feedback(user_id=user, decision_id=did, source_snapshot={},
                            window_score=score, observed_at_s=closed, query_index=(start%300)//5)
                        if frame < 600:
                            pending[frame+2] = event
                        else:
                            withheld += int(event is not None)
                    store.record(dict(decision_id=did, episode_id=episode, user_id=user, scored_at_time_s=closed,
                                      source_snapshot_hash=window[0]["effective_snapshot"]["effective_hash"],
                                      window_end_time_s=closed, score=score), event)
                    if event is not None and frame >= 600:
                        store.delivered(event["feedback_id"], dict(status="withheld_frozen_owner_only"))
                frame += 1
            else:
                require(req["op"] == "finish" and frame == 900 and not pending, "premature frozen export")
                gap = json.loads(owner.receipt.read(root/"run_identity.json"))["identity"]["study"]["evaluation_initial"]["gap_m"]
                score = report_phase(user, frozen, goals, gap)
                export = signed(key, dict(opening=body, source_frames=frame, outcome_chain=chain,
                                frozen_feedback_withheld=withheld, score=score))
                raw = owner.encode(export)
                owner.new_file(private/"frozen.json", raw)
                owner.sync_dir(private)
                value = owner.digest(raw)
            outbox.send_bytes(owner.encode(signed(key, dict(**req, value=value))))
            if req["op"] == "feedback" and value is not None:
                store.delivered(value["feedback_id"], dict(status="released_to_adaptation_channel", frame=frame))
            if req["op"] == "finish":
                return
    finally:
        if journal is not None:
            journal.close()
