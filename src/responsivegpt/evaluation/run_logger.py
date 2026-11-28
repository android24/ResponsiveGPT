import json
import os
from datetime import datetime
import uuid
from ..application.run_identity import RunDirectory
from ..infrastructure.atomic_io import atomic_json,append_json_record
from ..infrastructure.request_ledger import RequestLedger

class RunLogger:
    def __init__(
        self,
        runs_root: str = "runs",
        tag: str = "run",
        run_dir: str | None = None,
        *,
        mode: str = "create",
        identity: dict | None = None,
    ):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_tag = "".join([c if c.isalnum() or c in "-_." else "_" for c in tag])[:64]
        self.run_dir = run_dir or os.path.join(
            runs_root, f"{ts}_{safe_tag}_{uuid.uuid4().hex}"
        )
        self._owner = RunDirectory(self.run_dir, mode=mode, identity=identity)
        self.run_id = self._owner.run_id
        self.ledger=RequestLedger(os.path.join(self.run_dir,'requests.sqlite'),run_id=self.run_id,
            identity_hash=self._owner.identity_hash)
        self.decisions_path = os.path.join(self.run_dir, "decisions.jsonl")
        self.config_path = os.path.join(self.run_dir, "config.json")

    def write_config(self, config: dict) -> None:
        self._assert_writer()
        if os.path.exists(self.config_path):
            with open(self.config_path, encoding="utf-8") as f:
                if json.load(f) != config:
                    raise ValueError("Run config changed; existing evidence is immutable")
            return
        atomic_json(self.config_path,config)

    def close(self):
        if getattr(self,'ledger',None) is not None:
            self.ledger.close();self.ledger=None
        if getattr(self, "_owner", None) is not None:
            self._owner.close()

    def __del__(self):
        self.close()

    def _assert_writer(self):
        if getattr(getattr(self,'_owner',None),'_lock',None) is None:
            raise RuntimeError('Run writer is closed; reacquire ownership before writing')

    def append_decision(self, record: dict) -> None:
        self._assert_writer()
        append_json_record(self.decisions_path,record)

    def write_evidence_snapshot(self, evidence_pack: dict) -> dict:
        """Preserve exact native-tick evidence even when frame traces are compact."""
        from ..application.action_contract import canonical_hash
        self._assert_writer()

        digest = canonical_hash(evidence_pack)
        relative_path = f"evidence_packs/{digest}.json"
        path = os.path.join(self.run_dir, relative_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as stream:
                if canonical_hash(json.load(stream)) != digest:
                    raise ValueError("Evidence snapshot hash mismatch")
        else:
            atomic_json(path,evidence_pack)
        return {"path": relative_path, "sha256": digest, "hash_scope": "canonical_json"}
