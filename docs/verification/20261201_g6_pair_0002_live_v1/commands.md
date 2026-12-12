# Pair 0002: executed commands and boundaries

Working directory: worktree bound in the plan. The user approved digest prefix
`c4d9e947`, a continuous 60-minute window, and the difference between the $40
local dispatch allowance and provider settlement. No account values were printed.

```sh
P=docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py check --plan "$P"
pmset -g batt
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py authorize --plan "$P" --approved-plan-sha256 c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705 --approval-text '批准清单 c4d9e947，机器可连续使用 60 分钟，接受上述预算与结算差异。'
```

The following was the body of the one live `/opt/anaconda3/bin/python -B -c`
invocation (line breaks expanded). This is historical, not a retry instruction.

```python
import os, sys
from pathlib import Path
root = Path.cwd()
sys.path[:0] = [str(root/"src"), str(root)]
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.interface.g6_cloud_development import main
acct = Path("/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT")
cfg = load_private_env(acct/".env", acct/"config/accounts.local.json")
os.environ.update({k: cfg[k] for k in ("JIEKOU_API_KEY", "G6_JIEKOU_BASE_URL", "PRIMARY_MODEL",
    "OLLAMA_BASE_URL", "OLLAMA_EMBED_MODEL", "OLLAMA_EMBED_DIGEST") if k in cfg})
p = root/"docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json"
sys.exit(main(["execute", "--plan", str(p), "--authorization", str(p.with_name("authorization.json"))]))
```

After launch, `/opt/anaconda3/bin/python -B docs/verification/20261201_g6_pair_0002_live_v1/review.py status`
reads only the native counters. Its `terminal` and `seal` modes are for create-only
terminal records, never for dispatch. The frozen paired contrast is undefined
unless *both* technical checks and both 300-frame observed evaluations pass.
