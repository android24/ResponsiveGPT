"""Selected-route limits; values are checked against the frozen W0 contract."""

from collections import OrderedDict
from pathlib import Path

HISTORY_FRAMES = 64
CACHE_ENTRIES = 256
MAX_RUN_FRAMES = 10000
RAG_TOP_K = 4


class RunCacheBudget:
    """One LRU across run-owned result files and embedding memory entries."""

    def __init__(self, root, *, max_entries=CACHE_ENTRIES):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if type(max_entries) is not int or max_entries <= 0:
            raise ValueError("Invalid cache bound")
        self.max_entries = max_entries
        self.entries = OrderedDict()
        self.evictions = 0
        self.peak_entries = 0
        for path in sorted(
            self.root.rglob("*.json"), key=lambda p: p.stat().st_mtime_ns
        ):
            self.touch_file(path)

    def touch(self, key, drop):
        self.entries.pop(key, None)
        self.entries[key] = drop
        while len(self.entries) > self.max_entries:
            _, remove = self.entries.popitem(last=False)
            remove()
            self.evictions += 1
        self.peak_entries = max(self.peak_entries, len(self.entries))

    def touch_file(self, path):
        path = Path(path).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Cache eviction requires an owned run path")
        self.touch(("file", str(path)), lambda: path.unlink(missing_ok=True))

    def stats(self):
        return {
            "max_entries": self.max_entries,
            "entries": len(self.entries),
            "peak_entries": self.peak_entries,
            "evictions": self.evictions,
            "scope": "combined run-owned JSON results, embedding memory and knowledge-vector memo; raw request ledger is never evicted",
        }


def append_history(history, value, *, limit=HISTORY_FRAMES):
    history.append(value)
    if len(history) > limit:
        del history[:-limit]
