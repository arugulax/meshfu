"""Wardriving: while a session is running, every packet heard is written down with where this server was at that
moment and how well the packet was heard. Driving, walking or flying a route this way maps where the mesh reaches.

Only receiving: nothing is transmitted. A packet is logged only when the server's own position is fresh (under a
minute old), so a session without a position source records nothing and says so.
"""
import csv, io, math, time

FRESH_S = 60
MAX_POINTS = 50000                 # handed out at once


def _km(a, b):
    r = math.pi / 180
    h = math.sin((b[0] - a[0]) * r / 2) ** 2 + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin((b[1] - a[1]) * r / 2) ** 2
    return 12742.0176 * math.asin(min(1.0, math.sqrt(h)))


class Wardrive:
    def __init__(self, store, hub, location, enabled=lambda: True):
        self.store, self.location, self.enabled = store, location, enabled
        self.skipped = 0
        hub.listeners.append(self._on_event)

    def state(self):
        return self.store.pref("wardrive") or {"on": False, "session": None, "since": None}

    def view(self):
        st = self.state()
        fix = self.location.best
        return dict(st, has_position=bool(fix and time.time() - (fix.get("t") or 0) < FRESH_S), skipped=self.skipped, sessions=self.sessions())

    def set(self, on, name=None):
        st = self.state()
        if on:
            name = (str(name or "").strip() or time.strftime("Session %Y-%m-%d %H:%M"))[:60]
            st = {"on": True, "session": name, "since": time.time()}
            self.skipped = 0
        else:
            st = {"on": False, "session": st.get("session"), "since": None}
        self.store.set_pref("wardrive", st)
        return self.view()

    def _on_event(self, radio_id, kind, p):
        if kind != "packet" or not isinstance(p, dict) or p.get("dir") != "rx" or (p.get("snr") is None and p.get("rssi") is None):
            return
        st = self.state()
        if not st.get("on") or not self.enabled():
            return
        fix = self.location.best
        if not fix or time.time() - (fix.get("t") or 0) > FRESH_S:
            self.skipped += 1
            return
        self.store._run("INSERT INTO wardrive (session, t, lat, lon, alt, radio_id, src, kind, snr, rssi, hops) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (st["session"], p.get("t") or time.time(), fix["lat"], fix["lon"], fix.get("alt"), radio_id, p.get("src"), p.get("kind"), p.get("snr"), p.get("rssi"), p.get("hops")))

    def sessions(self):
        out = []
        for r in self.store._all("SELECT session, COUNT(*) AS points, MIN(t) AS first, MAX(t) AS last, COUNT(DISTINCT src) AS nodes, AVG(snr) AS snr FROM wardrive GROUP BY session ORDER BY last DESC"):
            pts = self.store._all("SELECT lat, lon FROM wardrive WHERE session=? ORDER BY t", (r["session"],))
            km, prev = 0.0, None
            for q in pts:
                cur = (q["lat"], q["lon"])
                if prev and cur != prev:
                    km += _km(prev, cur)
                prev = cur
            out.append(dict(r, km=round(km, 2), snr=None if r["snr"] is None else round(r["snr"], 1)))
        return out

    def points(self, session=None):
        sql, args = "SELECT t, lat, lon, alt, radio_id, src, kind, snr, rssi, hops, session FROM wardrive", []
        if session:
            sql, args = sql + " WHERE session=?", [session]
        return self.store._all(sql + " ORDER BY t DESC LIMIT %d" % MAX_POINTS, args)

    def geojson(self, session=None):
        def color(snr):
            return "#888888" if snr is None else "#16a34a" if snr >= 5 else "#84cc16" if snr >= 0 else "#d97706" if snr >= -7 else "#dc2626"
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"color": color(p["snr"]), "snr": p["snr"], "rssi": p["rssi"], "src": p["src"], "t": p["t"], "hops": p["hops"]},
             "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]}} for p in self.points(session)]}

    def csv(self, session=None):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["time_utc", "latitude", "longitude", "altitude_m", "radio", "node", "packet", "snr_db", "rssi_dbm", "hops", "session"])
        for p in reversed(self.points(session)):
            w.writerow([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(p["t"])), p["lat"], p["lon"], p["alt"], p["radio_id"], p["src"], p["kind"], p["snr"], p["rssi"], p["hops"], p["session"]])
        return out.getvalue()

    def remove(self, session):
        self.store._run("DELETE FROM wardrive WHERE session=?", (session,))
        return True
