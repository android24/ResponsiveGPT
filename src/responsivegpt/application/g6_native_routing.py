"""Native G6 selection, separate from admission. DEV-05 routes are offline only."""
from dataclasses import dataclass
from types import MappingProxyType

from ..domain.preference_state import content_hash
from . import g6_presend_pair as pair, g6_presend_plan as fixture
from . import g6_r4_second_unit as second, g6_r4_unstarted as supplement, g6_window_candidate as candidate
from .g6_matched_controls_v2 import ARMS


VERSION = "g6_dev05_native_routing_v2"
SCOPE = "C1_SIMULATED_PREFERENCE_VARIABILITY_DEVELOPMENT_ONLY"
MODEL_BINDING_SHA = "a2acb4198f20d8d1cb5f767a3ce60b710ef14da3a491453dffd42c5d739a9a2c"
# Public unit/context commitments in the sealed first draw, not private targets.
UNITS = MappingProxyType({
    "dev05-offline-20261206-01": "c14e6c531fecf022c671eef2108e00d1a69b16f68f14adcae725437d4ac05028",
    "dev05-offline-20261206-02": "6594bb085f494e12dd74cedffcc7535b716533e148cbece88b98f2f606ebd830",
})


def reserved(value):
    return isinstance(value, str) and value.startswith("dev05-")


def reject_dispatch(scope, slot):
    if not isinstance(slot, dict):
        raise PermissionError("malformed G6 routing slot")
    if scope == SCOPE or reserved(slot.get("unit_id")) or reserved(slot.get("slot_id")):
        raise PermissionError("DEV-05 native selection is offline only; no dispatch")
    # Protect the sealed public contexts even if both legacy labels are substituted.
    public = slot.get("public_execution")
    if isinstance(public, dict) and {"initial","programs"} <= public.keys() and "evaluation_initial" in slot:
        for uid, digest in UNITS.items():
            if content_hash(dict(unit=uid, programs=public["programs"], adaptation_initial=public["initial"],
                                 evaluation_initial=slot["evaluation_initial"])) == digest:
                raise PermissionError("DEV-05 contexts cannot enter a legacy dispatch scope")


@dataclass(frozen=True)
class NativeRoute:
    study: bool
    identity_kind: str | None
    window_runner: bool
    presend_model: bool
    offline_unit: str | None = None
    arm: str | None = None

    def config_fields(self, root, binding):
        if self.offline_unit and content_hash(binding) != MODEL_BINDING_SHA:
            raise PermissionError("unreviewed DEV-05 model or resource binding")
        fields = {}
        if self.study:
            fields["study_method"] = candidate.method_contract()
        if self.identity_kind:
            fields["presend"] = (fixture if self.identity_kind == "fixture" else pair).identity(root)
        if self.offline_unit:
            fields["native_route"] = dict(version=VERSION, unit=self.offline_unit, arm=self.arm,
                                          public_sha256=UNITS[self.offline_unit], dispatchable=False)
        return fields

    def runner_type(self):
        if self.window_runner:
            from .g6_window_cloud_runner import WindowCloudDevelopmentRunner
            return WindowCloudDevelopmentRunner
        from .g6_cloud_runner import CloudDevelopmentRunner
        return CloudDevelopmentRunner

    def model_type(self, role):
        if role not in ("fast", "slow"):
            raise ValueError("unknown G6 transport role")
        if self.presend_model:
            from scripts.g6_presend_transport import PreSendCandidateModel
            return PreSendCandidateModel
        from .g6_cloud_runtime import DevelopmentChatModel
        return DevelopmentChatModel


def select(scope, slot):
    sid, uid, arm = slot.get("slot_id", ""), slot.get("unit_id"), slot.get("arm")
    if scope == SCOPE:
        if not isinstance(uid, str) or uid not in UNITS or arm not in ARMS or sid != uid + "__" + arm:
            raise PermissionError("unregistered DEV-05 unit/arm")
        p = slot.get("public_execution")
        if (set(slot) != {"slot_id","unit_id","arm","public_execution","evaluation_initial"} or
                not isinstance(p, dict) or set(p) != {"feedback_program","initial","max_frames","programs","protocol","reasoning_mode",
                           "run_limits","update_rule","users"}):
            raise PermissionError("unexpected DEV-05 public fields")
        public = dict(unit=uid, programs=p["programs"], adaptation_initial=p["initial"],
                      evaluation_initial=slot["evaluation_initial"])
        if (content_hash(public) != UNITS[uid] or p["feedback_program"] != "P1" or p["max_frames"] != 900
                or p["protocol"] != "online_predict_then_feedback" or not isinstance(p["users"], list)
                or len(p["users"]) != 1 or not isinstance(p["users"][0], str) or not p["users"][0]
                or content_hash(p["run_limits"]) != content_hash(
                    dict(max_attempts=600, max_tokens=2_000_000, stop_on_unresolved=True))
                or p["reasoning_mode"] != ("structured" if arm == "full" else "direct")
                or p["update_rule"] != ("risk_conditioned" if arm == "full" else "transparent")):
            raise PermissionError("DEV-05 public context or arm policy mismatch")
        return NativeRoute(True, "pair", True, True, uid, arm)

    reject_dispatch(scope, slot)  # no reserved ID may fall back to a legacy scope
    kind = ("fixture" if sid.startswith(fixture.PREFIX) else
            "pair" if sid.partition("__")[0] in pair.RESERVED_UNITS else None)
    return NativeRoute(sid.startswith("dev-cloud-r4-"), kind,
                       scope in (candidate.SCOPE, second.SCOPE, supplement.SCOPE, pair.SCOPE),
                       scope in (fixture.SCOPE, pair.SCOPE))
