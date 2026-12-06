"""Bring a Multimesh data folder into this program:  meshfu import-multimesh /path/to/multimesh/data

Copies radios (with their ids), nodes and what the user added to them, positions, messages, signal and battery
readings, the key library, people, bridges, web hooks and the color choice. The Multimesh folder is only read.
Meant for a fresh install: a radio id that already exists here is refused, so nothing is mixed."""
import json, os, sqlite3

from .core.store import PREFIX


def import_multimesh(store, folder):
    path = folder if folder.endswith(".db") else os.path.join(folder, "multimesh.db")
    if not os.path.isfile(path):
        raise ValueError("No Multimesh database found at %s." % path)
    old = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    old.row_factory = sqlite3.Row
    has = lambda table: old.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None
    cols = lambda table: [r[1] for r in old.execute("PRAGMA table_info(%s)" % table)]
    rows = lambda table: [dict(r) for r in old.execute("SELECT * FROM %s" % table)] if has(table) else []
    radios = rows("radios")
    clash = [r["id"] for r in radios if store.radio(r["id"])]
    if clash:
        raise ValueError("These radios already exist here: %s. Import into a new installation." % ", ".join(clash))
    done = {}

    def copy(table, target=None, keep=None, fix=None):
        target = target or table
        have = [r[1] for r in store._db.execute("PRAGMA table_info(%s)" % target)]
        n = 0
        for r in rows(table):
            if fix:
                r = fix(r)
                if r is None:
                    continue
            r = {k: v for k, v in r.items() if k in have and (keep is None or k in keep)}
            store._db.execute("INSERT INTO %s (%s) VALUES (%s)" % (target, ", ".join(r), ", ".join("?" for _ in r)), list(r.values()))
            n += 1
        done[table] = n

    with store.tx():
        copy("radios")
        copy("people")
        copy("nodes")
        copy("positions", keep=("radio_id", "node_id", "t", "lat", "lon", "alt", "channel", "precision", "source"))
        copy("messages", fix=lambda m: dict(m, seen=m.get("seen", 1) if m.get("seen") is not None else 1))
        copy("channel_lib")
        copy("bridges")
        copy("hooks")
        n = 0
        for m in rows("metrics"):
            for k in ("battery", "voltage", "snr"):
                if m.get(k) is not None:
                    store._db.execute("INSERT INTO metrics (radio_id, node_id, t, key, value) VALUES (?,?,?,?,?)", (m["radio_id"], m["node_id"], m["t"], k, m[k]))
                    n += 1
        done["readings"] = n
        seq = {}
        short = {v: k for k, v in PREFIX.items()}
        for r in radios:                         # ids are never reused: carry the counters on
            digits = "".join(c for c in r["id"] if c.isdigit())
            proto = short.get(r["id"][:2], r["protocol"])
            if digits:
                seq[proto] = max(seq.get(proto, 0), int(digits))
        for proto, n in seq.items():
            store.set_pref("radio_seq." + proto, max(n, store.pref("radio_seq." + proto) or 0))
        for s in rows("settings"):
            try:
                value = json.loads(s["value"])
            except (TypeError, ValueError):
                continue
            if s["key"] == "mine_color" or s["key"].startswith("chans:") or s["key"] == "lib:forgotten":
                store.set_pref(s["key"], value)
    old.close()
    return done
