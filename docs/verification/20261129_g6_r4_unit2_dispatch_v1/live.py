"""Invoke only the one approved native command with local config inherited in memory."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/"src"), str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract, g6_r4_second_unit as second
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.interface.g6_cloud_development import main


if __name__ == "__main__":
    action, account_root = sys.argv[1:]
    plan = ROOT / second.DISPATCH_DEST
    expected = "9019bac317ab566abb7c5f84cd7ad4e534a18a24eec9315e6168d0db4bd8b79d"
    if contract.sha(plan) != expected:
        raise PermissionError("Unapproved manifest")
    config = load_private_env(Path(account_root)/".env",Path(account_root)/"config/accounts.local.json")
    for k in ("JIEKOU_API_KEY","G6_JIEKOU_BASE_URL","PRIMARY_MODEL","OLLAMA_BASE_URL","OLLAMA_EMBED_MODEL","OLLAMA_EMBED_DIGEST"):
        if k in config:
            os.environ[k]=config[k]
    if action not in ("check","preflight","execute"):
        raise ValueError("Unknown action")
    args=[action,"--plan",str(plan)]
    if action=="execute":
        args+=["--authorization",str(plan.with_name("authorization.json"))]
    raise SystemExit(main(args))
