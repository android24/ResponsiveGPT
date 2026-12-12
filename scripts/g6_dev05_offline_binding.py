"""Explicit DEV-05 bindings for constructor tests only. No cloud plan or dispatch entry."""
from dataclasses import asdict, dataclass
import json
import sys
from types import MappingProxyType

from responsivegpt.application.g6_matched_controls import install_control
from responsivegpt.application.g6_matched_controls_v2 import MatchedDevelopmentRunnerV2
from responsivegpt.application.g6_window_cloud_runner import WindowCloudDevelopmentRunner
from responsivegpt.application.pattern_preference_baseline import install_pattern_policy
from responsivegpt.domain.preference_state import content_hash
from scripts import audit_g6_dev05_arm_bindings as review
from scripts.g6_presend_transport import PreSendCandidateModel
from scripts.audit_g6_dev04_criteria import require, sealed


VERSION = "g6_dev05_constructor_fixture_v1"
SOURCE = "140cb47f0c363de884998937469e05fdf232f6a9c4e94d2beb7e376f3e1ddd9b"
PRIOR = "docs/verification/20261206_g6_dev05_arm_bindings_v1/SHA256SUMS"
PRIOR_SHA = "455624c5b8b59595ff3b0adab14d76163f01d43e320a8dbe2e8ae615a3b77b0e"
HOOKS = MappingProxyType({
    "fixed_profile": (install_control,),
    "full_history_direct": (install_control,),
    "transparent_update": (MatchedDevelopmentRunnerV2._postwork,),
    "respond_pattern_plus_transparent": (install_pattern_policy, MatchedDevelopmentRunnerV2._postwork),
    "full": (review.writer.install,),
})


def symbol(component):
    return component.__module__ + "." + component.__qualname__


@dataclass(frozen=True)
class RolePort:
    role: str
    constructor: str
    chat_model: str
    max_completion_tokens: int
    max_retries: int
    fallback_model: str | None
    adapter_sha256: str
    policy_sha256: str
    model_reference_sha256: str


@dataclass(frozen=True)
class Binding:
    unit: str
    arm: str
    public_hash: str
    study_method: str
    effective_method: str
    runner: str
    hooks: tuple
    mode: str
    rule: str
    preference_policy: str
    fast: RolePort
    slow: RolePort
    scorer: str
    score_schema: str
    windows: tuple
    embedding_model: str
    embedding_digest: str

    @property
    def fingerprint(self):
        return content_hash(dict(version=VERSION, sources=SOURCE, draw=review.prepared.RECEIPT,
                                 design=review.prepared.DESIGN_SHA, binding=asdict(self)))


@dataclass(frozen=True)
class RunnerProbe:
    """Inert constructor. Its ports contain only public routing information."""
    constructor: str
    binding_sha256: str
    unit: str
    arm: str
    public_hash: str
    study_method: str
    effective_method: str
    mode: str
    rule: str
    hooks: tuple
    fast: RolePort
    slow: RolePort

    def role_receipts(self):
        return {p.role: dict(run_id="probe:"+self.binding_sha256, role=p.role, constructor=p.constructor,
                             port_sha256=content_hash(asdict(p))) for p in (self.fast,self.slow)}


@dataclass(frozen=True)
class ScoreProbe:
    binding_sha256: str
    scorer: str
    schema: str
    windows: tuple


class Resolver:
    def __init__(self):
        for line in sealed(PRIOR,PRIOR_SHA).decode().splitlines():
            digest, path = line.split("  ",1)
            sealed(path,digest)
        design, fairness = (review.load(*review.INPUTS[k]) for k in ("design","fairness"))
        require(review.prepared.identity(review.native.source_hashes()) == SOURCE, "unreviewed source inventory")
        require(fairness["method"] == review.writer.method_contract(), "R4 method drift")
        transport = review.native.technical.identity(review.ROOT)
        reference = design["observation"]["real_model_reference"]
        require(all(transport[k] == v for k,v in fairness["common"]["presend"].items())
                and transport["roles"] == ["fast","slow"], "pre-send contract drift")
        require(list(HOOKS) == design["order_within_each_unit"] == [a["arm"] for a in fairness["arms"]],
                "unsupported arm catalog")
        windows = tuple(map(tuple,design["observation"]["windows_s_half_open"]))
        require(windows == tuple(review.frozen.WINDOWS), "frozen windows drift")
        units = review.sealed_units()
        bindings, evaluation = {}, {}
        ports = [RolePort(role, symbol(PreSendCandidateModel), reference["chat_model"],
                          reference["max_completion_tokens"], reference["generation"]["max_retries"],
                          reference["generation"]["fallback"], transport["adapter_sha256"],
                          transport["policy_sha256"], content_hash(reference)) for role in ("fast","slow")]
        for uid, (_, key) in units.items():
            evaluation[uid] = key
            for policy in fairness["arms"]:
                arm = policy["arm"]
                bindings[uid,arm] = Binding(uid, arm, key.public_hash, review.writer.METHOD,
                    review.writer.METHOD if arm=="full" else arm, symbol(WindowCloudDevelopmentRunner),
                    tuple(map(symbol,HOOKS[arm])), policy["reasoning_mode"], policy["update_rule"],
                    policy["preference_policy"], *ports, symbol(review.frozen.slot_report), review.frozen.VERSION, windows,
                    reference["embedding_model"], reference["embedding_digest"])
        self._bindings, self._evaluation = MappingProxyType(bindings), MappingProxyType(evaluation)

    def keys(self):
        return tuple(self._bindings)

    def resolve(self, unit, arm):
        try:
            return self._bindings[unit,arm]
        except (KeyError,TypeError):
            raise ValueError("unregistered DEV-05 unit/arm") from None

    def construct(self, binding):
        """Only these inert constructors can be reached; no default or injectable live factory."""
        require(binding == self.resolve(binding.unit,binding.arm), "foreign or altered binding")
        role_probes = {symbol(PreSendCandidateModel):RolePort}
        runner_probes = {symbol(WindowCloudDevelopmentRunner):RunnerProbe}
        score_probes = {symbol(review.frozen.slot_report):ScoreProbe}
        roles = [role_probes[p.constructor](**asdict(p)) for p in (binding.fast,binding.slow)]
        return (runner_probes[binding.runner](binding.runner,binding.fingerprint,binding.unit,binding.arm,binding.public_hash,
                    binding.study_method,binding.effective_method,binding.mode,binding.rule,binding.hooks,*roles),
                score_probes[binding.scorer](binding.fingerprint,binding.scorer,binding.score_schema,binding.windows))

    def check_fixture_score(self, unit, arm, runner, scorer, record):
        """Check synthetic port/score compatibility. Never accept an actual research result here."""
        binding = self.resolve(unit,arm)
        require((runner,scorer) == self.construct(binding), "constructor receipt mismatch")
        require(record.get("origin") == VERSION and record.get("binding_sha256") == binding.fingerprint,
                "foreign fixture receipt")
        require(record.get("role_receipts") == runner.role_receipts(), "missing, fallback or foreign role receipt")
        key = self._evaluation[unit]
        # Hidden coordinates are opened only on the evaluator side, never during construction.
        receipt = review.load(review.prepared.BASE+"receipt.json",review.prepared.RECEIPT)
        owner = review.load(review.prepared.BASE+"owner/hidden-targets.json",
                            receipt["package_sha256"]["owner/hidden-targets.json"])
        require(set(owner) == set(self._evaluation) and
                review.prepared.target_fingerprint(owner[unit]) == key.target_fingerprint, "target drift")
        target_id = content_hash(dict(targets={"fixture:"+unit:owner[unit]},program="P1"))
        score = record.get("score")
        require(isinstance(score,dict), "missing evaluator receipt")
        require(tuple(record.get(k) for k in ("unit","arm","public_hash","effective_method")) ==
                (unit,arm,binding.public_hash,binding.effective_method), "wrong method or public inputs")
        require(record.get("run_id") == score.get("run_id") == "probe:"+binding.fingerprint and
                record.get("target_fingerprint") == key.target_fingerprint and
                score.get("target_identity") == target_id and score.get("evaluation_context") == key.evaluation_context,
                "wrong evaluation owner, context or run")
        try:
            return review.observed(record)
        except (KeyError,TypeError,AttributeError,OverflowError) as exc:
            raise ValueError("malformed synthetic technical or score receipt") from exc

    def check_fixture_pair(self, unit, control, full_inputs, control_inputs):
        """Verify the paired contract, never export a synthetic effect estimate."""
        require(control in HOOKS and control != "full", "expected registered control arm")
        full_ok = self.check_fixture_score(unit,"full",*full_inputs)
        control_ok = self.check_fixture_score(unit,control,*control_inputs)
        return full_ok and control_ok and review.contrast(
            full_inputs[2],control_inputs[2],expected_unit=self._evaluation[unit],arm=control) is not None


def report():
    resolver = Resolver()
    positions = []
    for unit, arm in resolver.keys():
        binding = resolver.resolve(unit,arm)
        runner, score = resolver.construct(binding)
        positions.append(dict(unit=unit,arm=arm,binding_sha256=score.binding_sha256,
            runner=runner.constructor,hooks=runner.hooks,mode=runner.mode,rule=runner.rule,
            study_method=runner.study_method, effective_method=runner.effective_method,policy=binding.preference_policy,
            public_input_sha256=binding.public_hash,role_ports=[asdict(runner.fast),asdict(runner.slow)],
            scorer=score.scorer,score_schema=score.schema,windows=score.windows))
    return dict(schema=VERSION, status="OFFLINE_CONSTRUCTORS_ONLY", positions=positions,
                dispatchable=False, research_slots_executed=0, model_calls=0, new_qualified_pairs=0,
                scientific_support="NOT_EVALUATED", formal_N=None)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed offline constructor probes only; no run mode.")
    sys.addaudithook(review.guard)
    print(json.dumps(report(),indent=2,sort_keys=True,allow_nan=False))
