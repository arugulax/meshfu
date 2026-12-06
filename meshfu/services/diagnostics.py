"""What the packet log says about a mesh: who fills the channel, how strong the signals are, and what looks wrong.

Everything here is worked out from the packets a radio heard and the readings nodes sent; nothing is asked of the
mesh. Findings are hints with their evidence, in plain words, not verdicts."""
import time
from collections import Counter, defaultdict

LEVELS = ("ok", "attention", "degraded")


def histogram(values, lo, hi, step):
    edges = [lo + i * step for i in range(int((hi - lo) / step) + 1)]
    counts = [0] * len(edges)
    for v in values:
        counts[max(0, min(len(edges) - 1, int((v - lo) // step)))] += 1
    return [{"from": e, "count": c} for e, c in zip(edges, counts)]


def stats(store, radio_id, hours=24):
    since = time.time() - hours * 3600
    rows = store._all("SELECT src, dst, kind, via, dir, snr, rssi, hops, size, packet_id, t FROM packets WHERE radio_id=? AND t>=?", (radio_id, since))
    rx = [r for r in rows if r["dir"] == "rx"]
    by_kind, by_node, bytes_by_node = Counter(r["kind"] or "?" for r in rx), Counter(r["src"] for r in rx if r["src"]), Counter()
    for r in rx:
        if r["src"]:
            bytes_by_node[r["src"]] += r["size"] or 0
    seen, dupes = Counter((r["src"], r["packet_id"]) for r in rx if r["packet_id"] and r["src"]), Counter()
    for (src, _), n in seen.items():
        if n > 1:
            dupes[src] += n - 1
    hourly = Counter(int((r["t"] - since) // 3600) for r in rx)
    return {"hours": hours, "received": len(rx), "sent": len(rows) - len(rx), "mqtt": sum(1 for r in rx if r["via"] == "mqtt"),
            "kinds": [{"kind": k, "count": n} for k, n in by_kind.most_common()],
            "nodes": [{"node_id": k, "count": n, "bytes": bytes_by_node[k], "duplicates": dupes.get(k, 0)} for k, n in by_node.most_common(25)],
            "snr": histogram([r["snr"] for r in rx if r["snr"] is not None], -20, 12, 2), "rssi": histogram([r["rssi"] for r in rx if r["rssi"] is not None], -130, -40, 10),
            "per_hour": [hourly.get(i, 0) for i in range(int(hours))], "direct": sum(1 for r in rx if r["hops"] == 0), "relayed": sum(1 for r in rx if (r["hops"] or 0) > 0)}


def findings(store, radio_id, hours=24, me=None):
    """[{level, node_id, title, why, try}] newest reasons first; the health band is the worst level found."""
    now = time.time()
    s = stats(store, radio_id, hours)
    out = []
    add = lambda level, node, title, why, tip: out.append({"level": level, "node_id": node, "title": title, "why": why, "try": tip})
    total = max(1, s["received"])
    for n in s["nodes"]:
        share = n["count"] / total
        if n["node_id"] != me and n["count"] >= 60 and share >= 0.35:
            add("degraded" if share >= 0.6 else "attention", n["node_id"], "A node is flooding the channel",
                "%d of the %d packets heard in %d hours came from it (%d %%)." % (n["count"], s["received"], hours, round(share * 100)),
                "Check how often it reports position and telemetry. A tracker or sensor set to report too often causes this.")
        if n["duplicates"] >= 20 and n["duplicates"] >= n["count"] * 0.4:
            add("attention", n["node_id"], "Many duplicate packets", "%d of its %d packets were duplicates of packets already heard." % (n["duplicates"], n["count"]),
                "Several repeaters in range are relaying the same packets. A lower hop limit on that node reduces this.")
    nodes = store.nodes(radio_id)
    for n in nodes:
        heard = n["last_heard"] or 0
        if n["battery"] is not None and n["battery"] <= 15 and now - heard < 86400:
            add("attention", n["node_id"], "Low battery", "It last reported %d %%." % round(n["battery"]), "Charge it or check its solar panel.")
        if n["hops"] == 0 and n["snr"] is not None and n["snr"] <= -15 and now - heard < 6 * 3600:
            add("attention", n["node_id"], "Weak direct link", "It is heard directly at %s dB, close to the limit." % n["snr"], "Improve the antenna position on either side, or add a node in between.")
        if (n["owned"] or n["nickname"]) and heard and 86400 < now - heard < 14 * 86400:
            add("attention", n["node_id"], "One of our nodes has gone quiet", "Last heard %d hours ago." % ((now - heard) // 3600), "Check its power and whether it has moved out of range.")
    util = store._all("SELECT node_id, MAX(value) AS v FROM metrics WHERE radio_id=? AND key='channel_utilization' AND t>=? GROUP BY node_id", (radio_id, now - 3 * 3600))
    for u in util:
        if u["v"] is not None and u["v"] >= 25:
            add("degraded" if u["v"] >= 40 else "attention", u["node_id"], "The channel is busy", "It measured %d %% channel utilization over the last 3 hours." % round(u["v"]),
                "Messages are delayed or lost above about 25 %. Fewer position and telemetry reports, or a faster preset, will help.")
    if s["received"] == 0 and hours >= 1:
        add("attention", None, "Nothing heard", "No packets were heard in the last %d hours." % hours, "Check the antenna, the frequency and preset, and that the radio is connected.")
    worst = max((LEVELS.index(f["level"]) for f in out), default=0)
    out.sort(key=lambda f: -LEVELS.index(f["level"]))
    return {"health": LEVELS[worst], "findings": out, "checked": {"packets": s["received"], "nodes": len(nodes), "hours": hours}}


def graph(store, radio_id, hours=24, me=None):
    """Who is heard through how many hops: nodes with their hop count, for a picture of the mesh around this radio."""
    since = time.time() - hours * 3600
    hops = defaultdict(list)
    for r in store._all("SELECT src, hops, snr FROM packets WHERE radio_id=? AND dir='rx' AND t>=? AND src IS NOT NULL AND hops IS NOT NULL", (radio_id, since)):
        hops[r["src"]].append((r["hops"], r["snr"]))
    out = []
    for node, seen in hops.items():
        if node == me:
            continue
        least = min(h for h, _ in seen)
        snrs = [s for h, s in seen if h == least and s is not None]
        out.append({"node_id": node, "hops": least, "packets": len(seen), "snr": round(sum(snrs) / len(snrs), 1) if snrs and least == 0 else None})
    return sorted(out, key=lambda n: (n["hops"], -n["packets"]))


def rf(store, radio_id, hours=24, me=None, buckets=48):
    """Signal over time and by node: what the Monitor's RF view draws."""
    now = time.time()
    since, width = now - hours * 3600, hours * 3600 / buckets
    rows = store._all("SELECT src, snr, rssi, hops, t FROM packets WHERE radio_id=? AND dir='rx' AND t>=? AND (snr IS NOT NULL OR rssi IS NOT NULL)", (radio_id, since))
    series = [{"t": since + (i + 0.5) * width, "count": 0, "snr": [], "rssi": []} for i in range(buckets)]
    nodes = {}
    for r in rows:
        b = series[min(buckets - 1, int((r["t"] - since) // width))]
        b["count"] += 1
        if r["snr"] is not None:
            b["snr"].append(r["snr"])
        if r["rssi"] is not None:
            b["rssi"].append(r["rssi"])
        if r["src"]:
            n = nodes.setdefault(r["src"], {"node_id": r["src"], "packets": 0, "snr": [], "rssi": [], "hops": None, "last": 0, "last_snr": None, "last_rssi": None})
            n["packets"] += 1
            if r["snr"] is not None:
                n["snr"].append(r["snr"])
            if r["rssi"] is not None:
                n["rssi"].append(r["rssi"])
            if r["hops"] is not None:
                n["hops"] = r["hops"] if n["hops"] is None else min(n["hops"], r["hops"])
            if r["t"] >= n["last"]:
                n["last"], n["last_snr"], n["last_rssi"] = r["t"], r["snr"], r["rssi"]
    avg = lambda v: round(sum(v) / len(v), 1) if v else None
    out_series = [{"t": b["t"], "count": b["count"], "snr": avg(b["snr"]), "snr_min": min(b["snr"]) if b["snr"] else None, "snr_max": max(b["snr"]) if b["snr"] else None, "rssi": avg(b["rssi"])} for b in series]
    out_nodes = [{"node_id": n["node_id"], "packets": n["packets"], "snr": avg(n["snr"]), "snr_min": min(n["snr"]) if n["snr"] else None, "snr_max": max(n["snr"]) if n["snr"] else None,
                  "rssi": avg(n["rssi"]), "hops": n["hops"], "last": n["last"], "last_snr": n["last_snr"], "last_rssi": n["last_rssi"]} for n in nodes.values()]
    # what this radio itself reports about the channel (utilization, airtime, noise), where its firmware does
    own = {}
    if me:
        for m in store._all("SELECT t, key, value FROM metrics WHERE radio_id=? AND node_id=? AND t>=? ORDER BY t", (radio_id, me, since)):
            k = m["key"]
            if any(w in k.lower() for w in ("util", "air", "noise", "rx", "tx", "bad", "dupe")):
                own.setdefault(k, []).append([m["t"], m["value"]])
    all_snr = [x for n in nodes.values() for x in n["snr"]]
    return {"hours": hours, "packets": len(rows), "snr": avg(all_snr), "margin": None if not all_snr else round(min(all_snr), 1), "series": out_series,
            "nodes": sorted(out_nodes, key=lambda n: -n["packets"])[:100], "own": {k: v[-200:] for k, v in own.items()}}
