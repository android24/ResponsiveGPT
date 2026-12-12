"""Offline checks on native plan/authorization paths and the actual reservation ledger."""
from contextlib import closing, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract, g6_r4_second_unit as second
from responsivegpt.infrastructure.request_ledger import RequestLedger, RequestUnresolved, ReservationExceeded
from responsivegpt.interface import g6_cloud_development as cli


class SecondUnitTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        original = contract.ROOT
        path = original / second.DEST
        plan = json.loads(path.read_bytes())
        self.path = root / second.DEST
        self.auth = self.path.with_name("authorization.json")
        for rel in [second.DESIGN, second.RATES, Path(plan["holdout_manifest"]["path"]),
                    *(second.DEST.parent/plan[k] for k in ("split","targets","exposure_index"))]:
            dest = root/rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes((original/rel).read_bytes())
        self.plan = dict(plan, execution_path=str(self.path))
        self.save()
        self.enterContext(patch.object(contract,"ROOT",root))
        self.enterContext(patch.object(contract,"source_hashes",return_value=plan["source_sha256"]))
        self.enterContext(patch.object(contract,"bound_settings",side_effect=AssertionError("private settings touched")))
        self.enterContext(patch.object(cli,"check_readiness",side_effect=AssertionError("gateway probed")))

    def save(self):
        self.path.write_text(json.dumps(self.plan))

    def test_native_offline_check_and_no_cloud_preflight(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["check","--plan",str(self.path)]),0)
        self.assertEqual(json.loads(out.getvalue())["admission"]["conditional_upper_usd"],"92.77")
        with self.assertRaisesRegex(PermissionError,"USD 100"):
            cli.main(["preflight","--plan",str(self.path)])
        self.assertFalse(self.auth.exists())

    def test_changed_seed_with_updated_member_hash(self):
        p=self.path.with_name(self.plan["split"])
        data=json.loads(p.read_bytes())
        p.write_text(json.dumps(dict(data,seed=data["seed"]+"-changed")))
        self.plan["split_sha256"]=contract.sha(p)
        self.save()
        with self.assertRaisesRegex(PermissionError,"immutable limits changed"):
            contract.validate_plan(self.path)

    def test_slot_order_budget_caps_and_self_attestation(self):
        original=deepcopy(self.plan)
        for field in ("arm","order","tokens","account_verified","output_limit"):
            self.plan=deepcopy(original)
            if field=="arm":
                self.plan["slots"][0]["arm"]="full"
            elif field=="order":
                self.plan["slots"].reverse()
            elif field=="tokens":
                self.plan["slots"][1]["public_execution"]["run_limits"]["max_tokens"]+=1
            elif field=="output_limit":
                self.plan["binding"]["max_completion_tokens"]-=1
            else:
                self.plan["admission"]["dispatch_status"]="CLEARED"
            self.save()
            with self.subTest(field=field), self.assertRaises(PermissionError):
                contract.validate_plan(self.path)

    def test_second_unit_cannot_strip_costed_scope(self):
        del self.plan["admission"]
        self.plan["scope"]="PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7"
        del self.plan["candidate"]
        self.save()
        with self.assertRaisesRegex(PermissionError,"Reserved second R4"):
            contract.validate_plan(self.path)

    def test_authorization_even_exact_text_cannot_grant_spending(self):
        with self.assertRaisesRegex(PermissionError,"USD 100"):
            cli.authorize(self.path,approved_sha256=contract.sha(self.path),approval_text="fixture")
        self.assertFalse(self.auth.exists())
        record=dict(schema_version=contract.VERSION+":authorization",status="AUTHORIZED_SINGLE_USE_DEVELOPMENT",
                    explicit_user_approval=True,approval_text="fixture",budgets=self.plan["budgets"])
        for digest,reason in [(self.plan["admission"]["design_sha256"],"exact draft SHA"),
                              ("066107ba27bf43b3371de0a3c61862dbb13e7d03a474ad8fd170610a34542877","exact draft SHA"),
                              (contract.sha(self.path),"USD 100")]:
            self.auth.write_text(json.dumps(dict(record,plan_sha256=digest)))
            with self.subTest(digest=digest), self.assertRaisesRegex(PermissionError,reason):
                cli.execute_batch(self.path,self.auth)
        with self.assertRaisesRegex(PermissionError,"USD 100"):
            cli.execute_slot(self.path,self.auth,self.plan["slots"][0]["slot_id"])
        self.assertFalse(self.path.with_name("runs").exists())
        self.assertFalse(self.path.with_name("batch-started.json").exists())

    def test_usd_bound_and_real_ledger_block_before_send(self):
        caps=self.plan["budgets"]
        with self.assertRaisesRegex(PermissionError,"exceeds USD 100"):
            second.price_bound(caps,2048,["1.75","0.175","16"])
        slot=self.plan["slots"][0]["public_execution"]
        with closing(RequestLedger(self.path.with_name("fixture.sqlite"),run_id="fixture",identity_hash="fixture",
                                   run_limits=slot["run_limits"])) as ledger:
            req=dict(logical_key="first",context="reactive",phase="fast",identity={},request={},model="fixture")
            with self.assertRaises(ReservationExceeded):
                ledger.prepare(**req,reservation=2_000_001)
            self.assertEqual(ledger.summary()["attempts"],0)
            first=ledger.prepare(**req,reservation=100)
            ledger.dispatch(first["attempt_id"])  # Local ledger transition only.
            for key in ("first","different"):
                with self.assertRaises(RequestUnresolved):
                    ledger.prepare(**dict(req,logical_key=key),reservation=100)
            self.assertEqual(ledger.summary()["attempts"],1)
