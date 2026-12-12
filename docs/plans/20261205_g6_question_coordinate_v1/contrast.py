"""Executable design fixture only. No runner, storage, model, or dispatch."""
from dataclasses import dataclass

from responsivegpt.domain.feedback import FeedbackEvent


SPEED = "progress_speed_mps"


@dataclass(frozen=True)
class Question:
    start: int
    candidate: str
    asked: str


class SingleQuestion:
    """Use the native reservation clock; preserve its original candidate."""

    def __init__(self, arm, gate):
        if arm not in ("native", "speed"):
            raise ValueError("unknown question policy")
        self.arm = arm
        self.gate = gate
        self.question = None
        self.received = False

    def issue(self, start, snapshot):
        if self.question is not None or not self.gate.due(start, snapshot):
            return None
        dim = self.gate.request["dimension"]
        self.question = Question(start, dim, dim if self.arm == "native" else SPEED)
        return self.question

    def accept(self, start, snapshot, event):
        q = self.question
        if not q or self.received or q.start != start or not self.gate.due(start, snapshot):
            raise ValueError("no current question")
        body = FeedbackEvent.parse(event).to_dict()
        decision_id = f"episode:{start // 300}:frame:{start}"
        expected = dict(user_id=snapshot["user_id"], dimension=q.asked,
                        source="controlled_simulation", scope="persistent", kind="explicit_preference",
                        target_decision_id=decision_id, feedback_id="P2:" + decision_id,
                        observed_at_time_s=(start+15)/5, arrived_at_time_s=(start+16)/5)
        if any(body[k] != v for k, v in expected.items()):
            raise ValueError("unbound answer")
        if q.asked == q.candidate:
            self.gate.attest(start, snapshot, body)
        self.received = True
        # Attestation is not permission. Native permits and the writer still decide.
        return "native_attestation" if q.asked == q.candidate else "information_only"
