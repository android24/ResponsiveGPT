import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import qualify_g6_presend_v2 as gate


class NativeFixtureGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name).resolve()
        self.path = self.folder / "development-plan.json"
        self.fixture = gate.fairness.FIXTURE
        self.raw = json.loads((self.fixture / self.path.name).read_bytes())
        self.raw.update(execution_path=str(self.path), source_sha256=gate.native.contract.source_hashes())
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.raw))

    def reject_without_claim(self, reason, draft=None):
        with patch.object(gate.native.cli, "claim_once", side_effect=AssertionError("premature claim")), \
                patch.object(gate.native.contract, "validate_plan", side_effect=AssertionError("premature admission")), \
                self.assertRaisesRegex(ValueError, reason):
            gate.run(self.path, draft or gate.fairness.DRAFT)
        self.assertFalse((self.folder / "runs").exists())
        self.assertFalse((self.folder / "batch-started.json").exists())

    def test_check_materializes_five_constructor_arguments_and_only_rebinds_owners(self):
        batch = gate.preflight(self.path)
        self.assertEqual([s.arm for s in batch.slots], list(gate.fairness.ARMS))
        for slot in batch.slots:
            cfg = json.loads(slot.config)
            historical = json.loads((self.fixture / "runs" / slot.sid / "config.json").read_bytes())
            self.assertEqual(cfg["g6_binding"]["plan_path"], str(self.path))
            self.assertEqual(cfg["g6_binding"]["authorization_sha256"], batch.ticket_sha)
            for key in ("plan_sha256", "plan_path", "authorization_path", "authorization_sha256"):
                del cfg["g6_binding"][key], historical["g6_binding"][key]
            self.assertEqual(gate.canonical(cfg), gate.canonical(historical))
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_missing_control_rejected_before_slot_or_native_admission(self):
        self.raw["slots"].pop(2)
        self.save()
        self.reject_without_claim("five arms in fixed order")

    def test_extra_full_feedback_in_draft_or_actual_slot_is_rejected(self):
        altered = json.loads(gate.fairness.DRAFT.read_bytes())
        altered["arms"][-1]["adaptation_feedback_limit"] = 9
        draft = self.folder / "unfair.json"
        draft.write_text(json.dumps(altered))
        self.reject_without_claim("full: exactly eight", draft)
        self.raw["slots"][-1]["public_execution"]["adaptation_feedback_limit"] = 9
        self.save()
        self.reject_without_claim("fixture schedule")

    def test_post_normalization_drift_in_last_arm_blocks_the_entire_batch(self):
        original = gate.native.contract.normalize_config
        calls = []
        def alter(public, **kwargs):
            cfg = original(public, **kwargs)
            calls.append(kwargs["slot_id"])
            if kwargs["slot_id"].endswith("__full"):
                cfg["run_limits"]["max_tokens"] += 1
            return cfg
        with patch.object(gate.native.contract, "normalize_config", side_effect=alter):
            self.reject_without_claim("full: normalized constructor input differs")
        self.assertEqual(len(calls), 5)

    def copy_public_members(self):
        for key in ("targets","split","exposure_index"):
            name = self.raw[key]
            (self.folder / name).write_bytes((self.fixture / name).read_bytes())

    def test_fresh_native_admission_uses_sealed_public_members_without_creating_slots(self):
        self.copy_public_members()
        before = set(self.folder.iterdir())
        with gate.fixture_only(), patch.object(gate.native.cli, "claim_once", side_effect=AssertionError("premature claim")):
            self.assertEqual(gate.native.contract.validate_plan(self.path), self.raw)
            with self.assertRaisesRegex(PermissionError, "no cloud"):
                gate.native.cli.authorize(self.path, approved_sha256=gate.native.contract.sha(self.path),approval_text="fixture")
        self.assertEqual(set(self.folder.iterdir()), before)

    def test_rehashed_target_split_and_exclusion_edits_still_fail_fixture_identity(self):
        self.copy_public_members()
        for field in ("targets","split","exposure_index"):
            p = self.folder / self.raw[field]
            original = p.read_bytes()
            changed = json.loads(original)
            if field == "targets":
                targets = next(iter(changed["targets_by_unit"].values()))
                next(iter(targets.values()))["progress_speed_mps"] -= 1
            elif field == "split":
                changed["independent_units"] = 1
            else:
                changed["holdout_target_fingerprints"].pop()
            p.write_text(json.dumps(changed))
            self.raw[field+"_sha256"] = gate.native.contract.sha(p)
            self.save()
            with self.subTest(field=field), gate.fixture_only(), self.assertRaisesRegex(PermissionError,"Pre-send fixture identity"):
                gate.native.contract.validate_plan(self.path)
            p.write_bytes(original)
            self.raw[field+"_sha256"] = gate.native.contract.sha(p)
        self.assertFalse((self.folder / "runs").exists())

    def test_fixture_scope_change_is_rejected_and_research_validator_still_requires_pool(self):
        self.copy_public_members()
        self.raw.update(scope="G6_R4_SOURCE_TIME_WINDOW_DEVELOPMENT_V1_NOT_G7")
        del self.raw["presend"]
        self.save()
        with gate.fixture_only(), self.assertRaisesRegex(PermissionError,"fixture cannot enter a research scope"):
            gate.native.contract.validate_plan(self.path)
        # A research-shaped plan cannot inherit the public-only exemption.
        split = self.folder / self.raw["split"]
        data = json.loads(split.read_bytes())
        data["role"] = "DEVELOPMENT_EXPOSED_NOT_FORMAL_HOLDOUT"
        split.write_text(json.dumps(data))
        self.raw["split_sha256"] = gate.native.contract.sha(split)
        for s in self.raw["slots"]:
            s["slot_id"] = s["unit_id"] + "__" + s["arm"]
        self.save()
        with gate.fixture_only(), self.assertRaisesRegex(PermissionError,"formal pool read refused: manifest.json"):
            gate.native.contract.validate_plan(self.path)
        self.assertFalse((self.folder / "authorization.json").exists())

    def test_original_qualified_fixture_is_never_reopened(self):
        with patch.object(gate.native.cli, "claim_once", side_effect=AssertionError("historical claim")), \
                self.assertRaisesRegex(PermissionError, "historical fixture"):
            gate.run(self.fixture / self.path.name)

    def test_checked_payload_reaches_constructor_and_failure_preserves_all_five_statuses(self):
        # Wiring-only double for native admission and the constructor. No provider, simulation or claim of execution.
        name = self.raw["targets"]
        (self.folder / name).write_bytes((self.fixture / name).read_bytes())
        batch = gate.preflight(self.path)
        observed = []
        def stop(root, cfg, targets):
            observed.append((root, gate.canonical(cfg)))
            raise ValueError("injected constructor stop")
        with patch.object(gate.native.contract, "validate_plan", return_value=self.raw), \
                patch.object(gate.native, "InMemoryRunner", side_effect=stop), \
                self.assertRaisesRegex(ValueError, "injected constructor stop"):
            gate.run(self.path)
        first = batch.slots[0]
        self.assertEqual(observed, [(self.folder / "runs" / first.sid, first.config)])
        state = json.loads((self.folder / "offline-status.json").read_bytes())
        self.assertEqual(state["status"], "STOPPED")
        self.assertEqual(state["slots"], {s.arm: "FAILED_OR_INTERRUPTED" if s is first else "NOT_STARTED"
                                          for s in batch.slots})
        self.assertEqual(state["results"], [])

    def test_all_five_handoffs_use_checked_values_not_mutable_normalizer_outputs(self):
        name = self.raw["targets"]
        (self.folder / name).write_bytes((self.fixture / name).read_bytes())
        batch = gate.preflight(self.path)
        original = gate.native.contract.normalize_config
        mutable = []
        seen = []

        def normalize(*args, **kwargs):
            cfg = original(*args, **kwargs)
            mutable.append(cfg)
            return cfg

        def admission(path):
            self.assertEqual(len(mutable), 5)
            for cfg in mutable:
                cfg["run_limits"]["max_tokens"] = 1
            return self.raw

        def sink(root, cfg, targets):
            seen.append((root.name, gate.canonical(cfg)))
            return SimpleNamespace(config=cfg, close=lambda: None, run=lambda: dict(technical_complete=True,status="fixture"),
                                   store=SimpleNamespace(rows=lambda kind: []))

        with patch.object(gate.native.contract, "normalize_config", side_effect=normalize), \
                patch.object(gate.native.contract, "validate_plan", side_effect=admission), \
                patch.object(gate.native, "InMemoryRunner", side_effect=sink), \
                patch.object(gate.native, "score_frozen_phase", return_value={}), \
                patch.object(gate.native, "compare", return_value={}):
            state = gate.run(self.path)
        self.assertEqual(seen, [(s.sid, s.config) for s in batch.slots])
        self.assertEqual(len(mutable), 5)
        self.assertEqual(state["slots"], dict.fromkeys(gate.fairness.ARMS, "VERIFIED"))
