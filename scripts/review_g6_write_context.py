"""Audit actual model inputs across frozen contexts, without running a policy."""
from collections import Counter
import json

from scripts import review_g6_commit_permission as old
from responsivegpt.domain.preference_state import content_hash

read, rows, require = old.read, old.rows, old.require


def differences(a, b, path=()):
    if type(a) is not type(b):
        return [path]
    if isinstance(a, dict) and a.keys() == b.keys():
        return [p for k in sorted(a) for p in differences(a[k], b[k], (*path, k))]
    if isinstance(a, list) and len(a) == len(b):
        return [p for i, (x, y) in enumerate(zip(a,b)) for p in differences(x, y, (*path, str(i)))]
    return [] if a == b else [path]


def requests(root):
    capsule = read(root/"freeze-capsule.json")
    n = capsule["cost_before_frozen"]["attempts"]
    ledger = rows(root/"requests.sqlite", "SELECT context,phase,state,request FROM attempts ORDER BY rowid")
    sent = [json.loads(line) for line in (root/"provider_calls.jsonl").read_text().splitlines()]
    require(capsule["source_frame"] == 600 and 0 < n < len(sent) == len(ledger), "incorrect ledger boundary")
    sequence = []
    for i, (item, event) in enumerate(zip(ledger,sent,strict=True)):
        exact = event["request"]
        require(item["state"] == "parsed" and json.loads(item["request"]) == exact, "ledger/transport divergence")
        if i < n:
            sequence.append((item["context"],item["phase"],exact))
    return sequence


def compare_requests(a, b):
    # No stripping of hashes, message content, or other model-visible fields.
    changed = [i for i in range(min(len(a),len(b))) if a[i] != b[i]]
    return dict(counts=[len(a),len(b)], first_difference_zero_based=(changed[0] if changed else
                min(len(a),len(b)) if len(a)!=len(b) else None), changed_aligned=len(changed),
                unequal_length=len(a)!=len(b), by_left_context=dict(Counter(a[i][0] for i in changed)),
                sequence_sha256=[content_hash(s) for s in (a,b)],
                status="STOP_INPUT_MISMATCH" if changed or len(a)!=len(b) else "MATCH")


def observations(root, initial):
    records = rows(root/"execution.sqlite","SELECT * FROM phases WHERE phase='outcome' AND frame_id<=600 ORDER BY frame_id")
    require([r["frame_id"] for r in records] == list(range(601)), "source frame gap")
    history = []
    for f,row in enumerate(records):
        ex = old.body(row)["execution"]
        require(ex["observation"]["source_frame"]==f, "foreign frame")
        if f == 600:
            require(all(ex["observation"][k]==v for k,v in initial.items()), "wrong first frozen observation")
            break
        history.append(content_hash([ex["observation"],ex["outcome"],ex["controller"],ex["effective_snapshot"]]))
    return history


def explain(root, request):
    envelope = json.loads(request["messages"][1]["content"])
    task = envelope["task"]
    require(content_hash(task)==envelope["input_sha256"], "unbound model task")
    evidence, = task["evidence"]
    fid = evidence["feedback"]["feedback_id"]
    original = read(root/"candidate-windows.json")
    receipt = evidence["window_qualification"]["input_hash"]
    source = original["inputs"][fid]
    owner = read(root/"run_identity.json")
    require(owner["identity_hash"]==content_hash(owner["identity"]) and original["run_id"]==owner["run_id"] and
            content_hash(source)==original["qualifications"][fid]["input_hash"]==receipt and
            source["owner"]["run_id"]==owner["run_id"] and source["owner"]["identity_hash"]==owner["identity_hash"],
            "unbound evidence or foreign private owner")
    return envelope,source,owner,fid
