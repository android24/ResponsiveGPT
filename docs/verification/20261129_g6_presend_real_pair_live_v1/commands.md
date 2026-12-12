# Procedure actually used

Working directory: the worktree bound in the frozen development plan. Python: /opt/anaconda3/bin/python, bytecode writes disabled. The prior admission audit describes the 83 offline tests. No method, transport, price, timeout or evaluation code was changed for the live batch.

The user approved this specific 60-minute pair after being told the local dispatch allowance ($40) is not a provider settlement limit. No old authorization was reused. The native CLI bound the receipt to the full SHA below. The launch commands are historical, single use; **do not repeat them**.

```sh
P=docs/plans/20261129_g6_presend_real_pair_v1/development-plan.json
python3 scripts/check_route_acceptance.py --before G6
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py authorize --plan "$P" --approved-plan-sha256 5d44805637777cf61ca64cc7053fcb4e5df843e78fd296ac03442bf6038fef90 --approval-text '可以，现在开始。对应已明确的 5d448056 两组真实技术验收：Full 后 fixed_profile，60 分钟，40 美元本地派发预算非结算硬上限，任一组失败即停，不重跑旧实验。'
```

The actual launch was a single `/opt/anaconda3/bin/python -B -c` invocation of the following code (line breaks expanded). This used only the existing local account loader. No secret value was logged or archived.

```python
import os, sys
from pathlib import Path
root = Path.cwd()
sys.path[:0] = [str(root/"src"), str(root)]
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.interface.g6_cloud_development import main
acct = Path("/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT")
cfg = load_private_env(acct/".env", acct/"config/accounts.local.json")
os.environ.update({k:cfg[k] for k in ("JIEKOU_API_KEY","G6_JIEKOU_BASE_URL","PRIMARY_MODEL",
    "OLLAMA_BASE_URL","OLLAMA_EMBED_MODEL","OLLAMA_EMBED_DIGEST") if k in cfg})
p = root/"docs/plans/20261129_g6_presend_real_pair_v1/development-plan.json"
sys.exit(main(["execute","--plan",str(p),"--authorization",str(p.with_name("authorization.json"))]))
```

Read-only status: `/opt/anaconda3/bin/python -B docs/verification/20261129_g6_presend_real_pair_live_v1/review.py`. Running `--terminal` additionally writes the terminal review once, after both slots have a terminal disposition. The independent review reads SQLite in read-only mode and matches the native receipt, batch, result and accounting. Sealing records the hashes of the raw evidence including nonempty WALs; volatile SHM files are excluded.
