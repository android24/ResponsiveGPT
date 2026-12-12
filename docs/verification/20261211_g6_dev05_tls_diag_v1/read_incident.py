from pathlib import Path
import collections,json,sqlite3,math,hashlib
from contextlib import closing
from datetime import datetime
from statistics import median
r=Path("runs/g6_dev05_fb4efeb1_01").resolve()
p=r/"runs/dev05-offline-20261206-01__fixed_profile"
def log(name):
 return [json.loads(l) for l in (p/name).read_text().splitlines()]
def quant(v):
 a=sorted(v);return dict(n=len(a),min=round(min(a),3),median=round(median(a),3),p95_nearest_rank=round(a[math.ceil(.95*len(a))-1],3),max=round(max(a),3))
with closing(sqlite3.connect((p/"requests.sqlite").as_uri()+"?mode=ro",uri=True)) as d:
 [(bad,elapsed,res)]=d.execute("select attempt_id,latency_ms,reservation from attempts where model=? and state=?",("gpt-5.2","unknown"))
 ev={}
 for a,st,t in d.execute("select attempt_id,state,occurred_at from events where state in (?,?,?)",("dispatch_started","parsed","unknown")): ev.setdefault(a,{})[st]=datetime.fromisoformat(t)
 detail=json.loads(d.execute("select detail from events where attempt_id=? and state=?",(bad,"unknown")).fetchone()[0])
trials=[dict(role=role,**{k:v for k,v in e.items() if k!="role"}) for role in ["fast","slow"] for e in log("g6-connection-"+role+".jsonl")]
def events(role,phase,event):
 return [e for e in trials if e["role"]==role and e["phase"]==phase and e["event"]==event]
all_tls=[e["duration_ns"]/1e6 for e in trials if e["phase"]=="tls_handshake" and e["event"]=="completed"]
counts={}
gaps={}
for role in ("fast","slow"):
 calls=events(role,"sdk_send","started"); tls_ids={e["attempt_id"] for e in events(role,"tls_handshake","started")}
 counts[role]=dict(sdk=len(calls),http11=len(events(role,"http11_exchange","started")),fresh_tls=len(tls_ids),
  tls_pass_ms=quant([e["duration_ns"]/1e6 for e in events(role,"tls_handshake","completed")]))
 prev=None; g=collections.Counter()
 for e in calls:
  a=e["attempt_id"]
  if prev:
   gap=(ev[a]["dispatch_started"]-ev[prev]["parsed"]).total_seconds()
   g[("gap_ge_5" if gap>=5 else "gap_lt_5")+("_fresh" if a in tls_ids else "_no_observed_fresh")]+=1
   if a==bad:badgap=gap
  prev=a
 gaps[role]=g
dials=log("g6-presend-dials.jsonl")
pivot=next(e["monotonic_ns"] for e in trials if e["attempt_id"]==bad and e["phase"]=="sdk_send")
out=dict(attempt=bad,at=ev[bad]["unknown"].isoformat(),dispatch=ev[bad]["dispatch_started"].isoformat(),error=detail["error_class"],http_status=detail.get("status_code"),raw_error_present=bool(detail.get("raw_error_response")),sdk_latency_ms=elapsed,reserved_tokens=res,
 failed_presend=[{k:v for k,v in e.items() if k!="attempt_id"} for e in dials if e["attempt_id"]==bad],
 failed_trace=[dict(phase=e["phase"],event=e["event"],since_sdk_ms=round((e["monotonic_ns"]-pivot)/1e6,3),duration_ms=round(e["duration_ns"]/1e6,3) if "duration_ns" in e else None) for e in trials if e["attempt_id"]==bad],
 counts=counts,tls_success_ms=quant(all_tls),tcp_connected_since_presend_start_ms=quant([e["elapsed_ms"] for e in dials if e["event"]=="tcp_connected"]),
 dial_counts=dict(collections.Counter(e["event"] for e in dials)),gaps_seconds_threshold_5_by_role=gaps,gap_before_failed_fast_s=badgap,
 hashes={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in [p/"g6-presend-dials.jsonl",p/"g6-connection-fast.jsonl",p/"g6-connection-slow.jsonl",r/"batch-status.json"]})
print(json.dumps(out))
