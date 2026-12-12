import json
from pathlib import Path
import sqlite3
from unittest import TestCase

from responsivegpt.application import g6_cloud_contract as contract, g6_r4_second_unit as second


class BudgetTests(TestCase):
    def test_open_and_final_costs_share_cap(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE attempts(model,reservation,usage,usage_status)")
        db.executemany("INSERT INTO attempts VALUES(?,?,?,?)",[
            ("gpt-5.2",100,json.dumps(dict(prompt_tokens=100,total_tokens=150)),"known"),
            ("gpt-5.2",2050,None,"unknown"),("nomic-embed-text",99999,None,"unknown")])
        self.assertEqual(second.check_reserved_spend(db),7*102+56*(50+2048))
        db.execute("INSERT INTO attempts VALUES(?,?,?,?)",("gpt-5.2",12_000_000,None,"unknown"))
        with self.assertRaisesRegex(PermissionError,"per-slot dispatch"):
            second.check_reserved_spend(db)

    def test_only_versioned_new_path_is_released(self):
        root=Path(contract.ROOT)
        # The consumed dispatch plan predates the four-unstarted entry. Audit
        # its archived policy, but do not accept its old code hash for execution.
        with self.assertRaisesRegex(PermissionError,"source identity drift"):
            contract.validate_plan(root/second.DISPATCH_DEST)
        new=contract.validate_plan(root/second.DISPATCH_DEST,check_sources=False)
        old=contract.validate_plan(root/second.DEST,check_sources=False)
        with self.assertRaises(PermissionError):
            second.require_dispatch_clearance(old)
        second.require_dispatch_clearance(new)
        for k in ("slots","budgets","binding","stop_policy","targets_sha256","split_sha256","candidate"):
            self.assertEqual(new[k],old[k],k)
