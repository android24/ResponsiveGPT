"""Verify the exported diagnosis under a socket guard and exercise fail-closed paths."""
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import restore
from review import HERE, ROOT, Inputs, db, require, run


def expect_error(call, text):
    try:
        call()
    except ValueError as exc:
        require(text in str(exc), 'unexpected rejection: ' + str(exc))
    else:
        raise AssertionError('expected rejection: ' + text)


def verify(archive):
    with patch.object(socket, 'socket', side_effect=AssertionError('network not allowed')) as guard:
        repeated = run(archive)
        require(json.loads(json.dumps(repeated)) == json.loads((HERE/'result.json').read_bytes()),
                'result not reproducible')
        guard.assert_not_called()
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root/'bad').write_bytes(b'corrupt')
        expect_error(lambda: Inputs(root).checked('bad', '0'*64), 'input differs')
        (root/'bad-wal').touch()
        expect_error(lambda: db(root/'bad'), 'cannot ignore WAL')
        target = root/'checkout'
        target.mkdir()
        (target/'bad').write_bytes(b'do not overwrite')
        (root/'restore-inputs.sha256').write_text(hashlib.sha256(b'corrupt').hexdigest()+'  bad\n')
        with patch.object(restore, 'ROOT', target), patch.object(restore, 'HERE', root):
            expect_error(lambda: restore.restore(root, install=True), 'Missing or changed')
            require((target/'bad').read_bytes()==b'do not overwrite','clobbered differing file')
    gates = {}
    for label, args in [('route', []), ('enter_G6', ['--before','G6']), ('enter_G7',['--before','G7'])]:
        proc = subprocess.run([sys.executable,str(ROOT/'scripts/check_route_acceptance.py'),*args],
                              cwd=ROOT, capture_output=True, text=True)
        gates[label] = json.loads(proc.stdout)
        require(proc.returncode==(2 if label=='enter_G7' else 0) and
                gates[label]['registry_integrity']=='PASS','unexpected gate state')
    print(json.dumps(dict(repeated_report_identical=True, negative_checks=3, socket_calls=0,
                          gates={k:v['validation_status'] for k,v in gates.items()},
                          g7_reason=gates['enter_G7']['gate_errors'])))


if __name__ == '__main__':
    verify(Path(sys.argv[1]).resolve())
