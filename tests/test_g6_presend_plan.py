from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as c, g6_cloud_runtime as runtime, g6_presend_plan as p
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from tests.g6_presend_wire import fixture


class IntegrationTests(TestCase):
    def setUp(self):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name).resolve()/"plan/development-plan.json"
        with patch.object(c,"load_private_env",side_effect=AssertionError("private credentials loaded")):
            cli.prepare(self.path.parent,units=1,window_candidate=True,presend_fixture=True)
        self.plan=c.validate_plan(self.path)

    def test_check_and_all_paid_entrypoints(self):
        path=self.path
        auth=path.with_name("authorization.json")
        with patch.object(c,"load_private_env",side_effect=AssertionError("private credentials loaded")), \
                patch.object(cli,"check_readiness",side_effect=AssertionError("gateway touched")):
            self.assertEqual(cli.main(["check","--plan",str(path)]),0)
            for action in (lambda:cli.main(["preflight","--plan",str(path)]),
                    lambda:cli.authorize(path,approved_sha256=c.sha(path),approval_text="fixture"),
                    lambda:cli.execute_batch(path,auth),
                    lambda:cli.execute_slot(path,auth,self.plan["slots"][0]["slot_id"])):
                with self.assertRaisesRegex(PermissionError,"no cloud"):
                    action()
        self.assertFalse(auth.exists())
        self.assertFalse(path.with_name("runs").exists())

    def test_drift(self):
        for key in ("policy_sha256","adapter_sha256","roles","runtime","cloud_inference_allowed"):
            changed=deepcopy(self.plan)
            changed["presend"][key]=None
            self.path.chmod(0o600)
            cli.atomic_json(self.path,changed)
            with self.subTest(key=key),self.assertRaises(PermissionError):
                c.validate_plan(self.path)

    def test_slot_set_and_budget_cannot_drift(self):
        for alteration in ("drop","reorder","raise","downgrade"):
            changed=deepcopy(self.plan)
            if alteration=="drop":
                changed["slots"].pop()
            elif alteration=="reorder":
                changed["slots"].reverse()
            elif alteration=="raise":
                changed["slots"][0]["public_execution"]["run_limits"]["max_tokens"]+=1
            else:
                from responsivegpt.application import g6_window_candidate
                changed.update(scope=g6_window_candidate.SCOPE)
                del changed["presend"]
            self.path.chmod(0o600)
            cli.atomic_json(self.path,changed)
            with self.subTest(alteration=alteration),self.assertRaises(PermissionError):
                c.validate_plan(self.path)

    def test_sdk_and_ledger_use_bound_role_and_receipt(self):
        path=self.path
        slot=self.plan["slots"][0]
        sid=slot["slot_id"]
        ticket=path.with_name("offline-fixture.json")
        cli.claim_once(ticket,dict(plan_sha256=c.sha(path),cloud_inference_allowed=False))
        cfg=c.normalize_config(slot["public_execution"],binding=self.plan["binding"],plan_path=path,
            plan_sha256=c.sha(path),authorization_path=ticket,authorization_sha256=c.sha(ticket),slot_id=sid)
        with self.assertRaisesRegex(PermissionError,"No bound offline fixture"):
            c.validate_config(cfg)
        root=path.parent/"runs"/sid
        root.mkdir(parents=True)
        (root/"run_identity.json").touch()
        with fixture(path,root):
            for role in ("fast","slow"):
                model,_,_,ledger,_=runtime.model_components(root,"fixture","fixture",cfg,role=role)
                try:
                    with model.usage_context("planning"):
                        self.assertIn("risk_forecast",model.complete_json("fixture","public "+role))
                finally:
                    model.client.close()
                    ledger.close()
                self.assertEqual(len((root/("wire-"+role+".jsonl")).read_text().splitlines()),1)
                self.assertEqual(json.loads((root/("transport-"+role+".json")).read_bytes())["presend"],self.plan["presend"])

    def test_expired_native_guard_after_first_timeout_prevents_any_post(self):
        path=self.path
        s=self.plan["slots"][0]
        ticket=path.with_name("offline-fixture.json")
        cli.claim_once(ticket,dict(plan_sha256=c.sha(path),cloud_inference_allowed=False))
        cfg=c.normalize_config(s["public_execution"],binding=self.plan["binding"],plan_path=path,
            plan_sha256=c.sha(path),authorization_path=ticket,authorization_sha256=c.sha(ticket),slot_id=s["slot_id"])
        root=path.parent/"runs"/s["slot_id"]
        root.mkdir(parents=True)
        (root/"run_identity.json").touch()
        with fixture(path,root):
            model,_,_,ledger,_=runtime.model_components(root,"fixture","fixture",cfg,role="fast")
            try:
                record=model.backend.record
                def expire(row):
                    record(row)
                    if row["event"]=="tcp_timeout_before_stream":
                        ledger.fault.deadline["deadline_wall_s"]=0
                model.backend.record=expire
                with model.usage_context("planning"),self.assertRaises(RequestUnresolved):
                    model.complete_json("fixture","public")
                self.assertFalse((root/"wire-fast.jsonl").exists())
                self.assertEqual([r["state"] for r in ledger.rows()],["unknown"])
                self.assertGreater(ledger.summary()["reserved_tokens"],0)
                self.assertNotIn(2,[json.loads(line)["dial"] for line in (root/"g6-presend-dials.jsonl").read_text().splitlines()])
            finally:
                model.client.close()
                ledger.close()
