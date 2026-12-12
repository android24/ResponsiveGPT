"""Use the native authorization and supervisor for just this single-use development supplement."""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract, g6_r4_unstarted as supplement
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.interface.g6_cloud_development import main

if __name__ == "__main__":
    account_root, digest, approval = sys.argv[1:]
    path = ROOT / supplement.DEST
    plan = contract.validate_plan(path)
    if contract.sha(path) != digest or time.time() >= plan["continuation"]["latest_end_epoch_s"]:
        raise PermissionError("Supplement identity changed or original machine window expired")
    cfg = load_private_env(Path(account_root)/".env", Path(account_root)/"config/accounts.local.json")
    for k in ("JIEKOU_API_KEY", "G6_JIEKOU_BASE_URL", "PRIMARY_MODEL", "OLLAMA_BASE_URL", "OLLAMA_EMBED_MODEL", "OLLAMA_EMBED_DIGEST"):
        if k in cfg:
            os.environ[k] = cfg[k]
    main(["authorize", "--plan", str(path), "--approved-plan-sha256", digest, "--approval-text", approval])
    raise SystemExit(main(["execute", "--plan", str(path), "--authorization", str(path.with_name("authorization.json"))]))
