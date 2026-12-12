"""Count candidate review opportunities, not model decisions, in the sealed R4 fixture."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sqlite3
import sys

from compare import Inputs, content_hash, require


def count(root):
    src=Inputs(root)
    verify=Path('docs/verification')
    local=src.bundle(verify/'20261128_g6_r4_transport_v1/manifest.json',
                     '71e778bb573a0b3d7e6c357a4a10d64907c7029283c08e4fda0c4e20f130bd99')
    real=src.bundle(verify/'20261128_g6_r4_cloud_live_v2/manifest.json',
                    'f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410')
    live=json.loads(real('candidate-review.json').read_bytes())
    conn=sqlite3.connect(':memory:')
    try:
        conn.deserialize(gzip.decompress(local('final-bridge/full/slow.sqlite.gz').read_bytes()))
        observations=[]
        for tid,b,status in conn.execute("select task_id,body,status from tasks where kind='preference' order by rowid"):
            task=json.loads(b)['payload']
            observations.append(dict(task_id=tid,input_sha256=content_hash(task),task_status=status,
                eligibility=task['required_conclusions']['eligibility'],permitted=task['permitted_proposal']['update_decision']))
    finally:
        conn.close()
    require(live['full']['status']=='NOT_STARTED_BATCH_STOP','R4 cloud evidence changed')
    return dict(scope='one exposed zero-cloud engineering fixture; not a live Full pair',
                tasks=observations,eligible_categories=dict(Counter(x['permitted'] for x in observations)),
                r4_live_full=live['full']['status'],r4_observed_pairs=live['observed_pair_count'],inputs=src.hashes)


if __name__=='__main__':
    print(json.dumps(count(Path(sys.argv[1]).resolve()),indent=2))
