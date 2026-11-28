"""Retain closed final runner bytes and independently verify the intermediate archive."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
ORIGINAL = Path('/private/tmp/responsivegpt_g2_resource_full4_v1_20261107')
DEST = HERE / 'resource_full4'

def digest_stream(stream):
    value = hashlib.sha256()
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            return value.hexdigest()
        value.update(chunk)

def sha(path):
    with path.open('rb') as stream:
        return digest_stream(stream)

def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')

assert not DEST.exists(), 'Retained final output must use a new directory'
result = json.loads((ORIGINAL / 'result.json').read_text())
assert result['result'] == 'PASS' and result['code_unchanged_during_run']
assert result['concurrent_observed'] == 4 and all(r['frames'] == 10000 for r in result['runs'])
assert result['complete_resume_added_provider_calls'] == 0
final = json.loads((HERE / 'final3/result.json').read_text())
identity = json.loads((ORIGINAL / 'validation-manifest.json').read_text())
assert identity['source_sha256'] == final['source_sha256']
assert final['success'] and final['run'] == 424
for name, wanted in final['source_sha256'].items():
    assert sha(ROOT / name) == wanted, name

shutil.copytree(ORIGINAL, DEST)
original_files = {str(p.relative_to(ORIGINAL)): sha(p) for p in sorted(ORIGINAL.rglob('*')) if p.is_file()}
retained_files = {str(p.relative_to(DEST)): sha(p) for p in sorted(DEST.rglob('*')) if p.is_file()}
assert original_files == retained_files
for name, wanted in final['source_sha256'].items():
    target = HERE / 'source_snapshot' / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / name, target)
    assert sha(target) == wanted
save('relocation-verification.json', {
    'result': 'BYTE_IDENTICAL',
    'verified_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    'actual_output_root': str(ORIGINAL),
    'retained_output_root': str(DEST.relative_to(ROOT)),
    'original_retained': True,
    'bytes_and_embedded_absolute_paths_unchanged': True,
    'path_interpretation': 'Embedded paths identify the actual execution root; the same relative suffix locates the retained byte-identical file. Source fixtures at the original local root also remain available during review.',
    'files': retained_files,
    'final_source_snapshot_files': len(final['source_sha256']),
})

archive_root = HERE / 'resource_full3_intermediate'
expected = json.loads((archive_root / 'raw-member-sha256.json').read_text())
seen = {}
with tarfile.open(archive_root / 'raw-evidence.tar.gz', 'r:gz') as archive:
    for member in archive:
        if not member.isfile():
            continue
        assert member.name not in seen and member.name in expected, member.name
        stream = archive.extractfile(member)
        assert stream is not None
        with stream:
            seen[member.name] = digest_stream(stream)
        assert seen[member.name] == expected[member.name], member.name
assert seen == expected
save('intermediate-archive-verification.json', {
    'result': 'PASS', 'members_verified': len(seen),
    'archive_sha256': sha(archive_root / 'raw-evidence.tar.gz'),
    'member_map_sha256': sha(archive_root / 'raw-member-sha256.json'),
    'scope': 'Exact intermediate 422-test source and raw evidence retained; never relabeled as final 424-test source acceptance.',
})
previous = json.loads((HERE / 'temporary-output-location.json').read_text())
save('temporary-output-location.json', {
    'superseded_preliminary_location_note': previous,
    'resource_full3_retention': 'resource_full3_intermediate/raw-evidence.tar.gz; all original members verified against raw-member-sha256.json',
    'resource_batch': 'resource_full4', 'actual_output': str(ORIGINAL),
    'retained_output': str(DEST.relative_to(ROOT)),
    'filesystem_project': '/dev/disk3s5 /System/Volumes/Data',
    'filesystem_tmp': '/dev/disk3s5 /System/Volumes/Data',
    'policy': 'Same local APFS volume, original code/configuration/source-frame counts/resource bounds and socket block. Final output copied byte-for-byte after process closure. Earlier failures and interruption retained.',
})
print(json.dumps({'result': 'RETAINED_AND_VERIFIED', 'final_raw_files': len(retained_files), 'intermediate_archive_members': len(seen), 'source_snapshot_files': len(final['source_sha256'])}))
