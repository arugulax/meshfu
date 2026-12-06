import time
from meshfu.core.store import Store
from meshfu.services.diagnostics import findings, graph, histogram, stats


def test_statistics_findings_and_graph():
    s = Store(":memory:")
    now = time.time()
    for i in range(100):                                    # a chatty tracker, each packet heard twice
        for _ in range(2):
            s.record_packet("mt1", {"t": now - 60 * i, "src": "!loud", "kind": "position", "packet_id": i, "snr": -4.0, "rssi": -100, "hops": 2, "raw": b"x" * 30,
                                    "facts": [{"fact": "node", "node_id": "!loud", "hops": 2}]})
    for i in range(20):
        s.record_packet("mt1", {"t": now - 90 * i, "src": "!near", "kind": "text", "packet_id": 1000 + i, "snr": -16.5, "rssi": -118, "hops": 0,
                                "facts": [{"fact": "node", "node_id": "!near", "snr": -16.5, "hops": 0, "battery": 9}]})
    s.record_packet("mt1", {"t": now - 30, "src": "!near", "kind": "telemetry", "facts": [{"fact": "metric", "node_id": "!near", "values": {"channel_utilization": 44}}]})
    s.record_packet("mt1", {"t": now - 10, "dir": "tx", "src": "!me", "kind": "text"})
    st = stats(s, "mt1", 24)
    assert (st["received"], st["sent"], st["kinds"][0]) == (221, 1, {"kind": "position", "count": 200})
    assert st["nodes"][0] == {"node_id": "!loud", "count": 200, "bytes": 6000, "duplicates": 100} and st["direct"] == 20 and st["relayed"] == 200
    assert sum(b["count"] for b in st["snr"]) == 220 and len(st["per_hour"]) == 24
    assert histogram([-30, 0, 50], -20, 12, 2)[0]["count"] == 1 and histogram([-30, 0, 50], -20, 12, 2)[-1]["count"] == 1
    f = findings(s, "mt1", 24, me="!me")
    titles = {(x["node_id"], x["title"]) for x in f["findings"]}
    assert f["health"] == "degraded" and f["findings"][0]["level"] == "degraded"
    assert {("!loud", "A node is flooding the channel"), ("!loud", "Many duplicate packets"), ("!near", "Low battery"), ("!near", "Weak direct link"), ("!near", "The channel is busy")} <= titles
    assert findings(Store(":memory:"), "mt1")["findings"][0]["title"] == "Nothing heard"
    g = graph(s, "mt1", 24, me="!me")
    assert [(n["node_id"], n["hops"]) for n in g] == [("!near", 0), ("!loud", 2)] and g[0]["snr"] == -16.5 and g[1]["snr"] is None
