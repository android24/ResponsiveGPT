"""Summarize the bounded host run; missing TCP counters never count as zero."""
import json
from pathlib import Path
from statistics import median


def stats(values):
    return dict(n=len(values), min=min(values), median=round(median(values),3), max=max(values)) if values else dict(n=0)


def summarize(data):
    rows = data["trials"]
    assert [r["n"] for r in rows] == list(range(1,13))
    assert data["host"] == "api.highwayapi.ai" and data["port"] == 443
    assert data["http_requests"] == data["model_requests"] == 0
    good = [r for r in rows if r["status"] == "ok"]
    observed = [r for r in rows if "tls_ms" in r]
    counters = [r for r in observed if r.get("tls_tx_retrans_delta") is not None]
    assert all(r["first_peer_ms"] is not None and r["first_peer_ms"] <= r["tls_ms"] for r in good)
    return dict(n=len(rows),ok=len(good),
        failures=[dict(n=r["n"],phase=r["failed_phase"],error=r["error"]) for r in rows if r["status"]!="ok"],
        timings_ms=dict(dns=stats([r["dns_ms"] for r in rows if "dns_ms" in r]),
            tcp=stats([r["tcp_ms"] for r in good]),
            first_peer_from_tls_start=stats([r["first_peer_ms"] for r in observed if r["first_peer_ms"] is not None]),
            successful_tls=stats([r["tls_ms"] for r in good])),
        peers=sorted({r["peer"] for r in observed}),tls_started=len(observed),
        past_5s=[r["n"] for r in observed if r["past_5s"]],
        verified_after_5s=[r["n"] for r in good if r["past_5s"]],
        tcp_stats_available=len(counters),
        pre_tls_tx_retrans=[r["n"] for r in counters if r["at_connect"]["retrans_packets"]>0],
        during_tls_tx_retrans=[r["n"] for r in counters if r["tls_tx_retrans_delta"]["retrans_packets"]>0],
        tcp_over_one_second=[r["n"] for r in good if r["tcp_ms"]>1000])


if __name__ == "__main__":
    path=Path(__file__).with_name("host-observation.json")
    print(json.dumps(summarize(json.loads(path.read_bytes())), indent=2))
