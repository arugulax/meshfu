"""The TAK gateway: mesh nodes as markers in ATAK, WinTAK and iTAK, and TAK users on this map.

TAK speaks Cursor on Target (CoT): small XML events over a stream. Two ways out, either or both:
  serve   TAK clients on the local network connect straight to this server, over TLS with certificates made here
          (each device gets a ready-made package to import) or, on a trusted network, plain TCP. Connected clients
          are passed each other's events, as a TAK server does;
  relay   this server connects to an outside TAK server and gives it the markers.
Nothing leaves until a radio is opted in. A node is sent where the map of "every channel" shows it, with how
rough that position is, and goes stale by itself if it is not heard of again. What TAK users report of themselves
is kept as "units" for the map here.

Chat: one mesh channel can be tied to TAK's shared room, "All Chat Rooms". Out: what is heard on the channel is
said in the room with the sender's name in front. Both: what TAK users say in the room also goes onto the channel
as "»TAK Name: words", cut to one packet and through the radio's airtime gate. Direct chat stays where it is.

Shapes: what people draw on the map here (a flood, a fire line, a search area, a shared pin) goes to TAK as a
drawing or a spot marker, is sent again now and then so that it does not expire, and is deleted in TAK when it
is deleted here. Shapes and markers that TAK users draw are kept, while they are current, for the map here."""
import asyncio, ssl, time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from .. import __version__

UNKNOWN = "9999999.0"
RESEND_S, STALE_S = 60, 300
SHAPES_EVERY, SHAPE_STALE_S, MAX_SHAPES_IN = 10, 86400, 500        # drawings go out on every tenth beat and last a day unless sent again
DEFAULTS = {"callsign": "MeshFu", "serve": {"on": False, "port": 8087, "tls": False}, "relay": {"on": False, "host": "", "port": 8087, "tls": False}, "radios": {},
            "chat": {"mode": "off", "radio": "", "channel": 0}, "share_self": "exact", "node_precision": "as_heard", "shapes": True}
ROOM = "All Chat Rooms"
MARK = "»TAK "
CHAT_GAP_S = 10                     # at most one line from TAK onto the mesh in this time


def chat_event(uid, callsign, message_id, words, now, fix=None):
    """A line said by this server in TAK's shared room."""
    mid = "meshfu-%s" % message_id
    detail = ('<__chat parent="RootContactGroup" groupOwner="false" messageId=%s chatroom=%s id=%s senderCallsign=%s>'
              '<chatgrp uid0=%s uid1=%s id=%s/></__chat><link uid=%s type="a-f-G-U-C" relation="p-p"/><remarks source=%s to=%s time=%s>%s</remarks>'
              % (quoteattr(mid), quoteattr(ROOM), quoteattr(ROOM), quoteattr(callsign), quoteattr(uid), quoteattr(ROOM), quoteattr(ROOM),
                 quoteattr(uid), quoteattr("BAO.F.ATAK." + uid), quoteattr(ROOM), quoteattr(stamp(now)), escape(words)))
    return event("GeoChat.%s.%s.%s" % (uid, ROOM, mid), "b-t-f", fix["lat"] if fix else 0.0, fix["lon"] if fix else 0.0, now, now + 86400, detail, how="h-g-i-g-o")


def read_chat(xml):
    """A chat line said in the shared room by a TAK user -> (message id, callsign, words), or None."""
    if len(xml) > 65536 or b"b-t-f" not in xml or b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        return None
    try:
        ev = ET.fromstring(xml)
    except ET.ParseError:
        return None
    chat, remarks = ev.find("detail/__chat"), ev.find("detail/remarks")
    if ev.get("type") != "b-t-f" or chat is None or remarks is None or chat.get("chatroom") != ROOM:
        return None                              # a private conversation between TAK users stays in TAK
    mid, words = chat.get("messageId") or ev.get("uid") or "", (remarks.text or "").strip()
    if not words or mid.startswith("meshfu-") or words.startswith("»"):
        return None
    return mid, (chat.get("senderCallsign") or "TAK")[:40], words


def to_mesh(sender, words, limit=200):
    text = "%s%s: %s" % (MARK, sender, " ".join(words.split()))
    raw = text.encode("utf-8")
    return text if len(raw) <= limit else raw[:limit - 3].decode("utf-8", "ignore") + "…"


def stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % (int(t * 1000) % 1000)


def unstamp(s):
    try:
        import calendar
        return calendar.timegm(time.strptime(s.split(".")[0].rstrip("Z"), "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, AttributeError):
        return None


def error_meters(precision):
    """How far off a position may be, from the bits of it that were sent: 32 bits is exact, 13 bits is within about 3 km."""
    if precision is None or precision >= 32:
        return 10.0
    if precision <= 0:
        return None
    return round(23_600_000 / 2 ** precision, 1)


def event(uid, kind, lat, lon, now, stale, detail, how="m-g", hae=None, ce=None):
    return ('<?xml version="1.0" encoding="UTF-8"?><event version="2.0" uid=%s type=%s how=%s time=%s start=%s stale=%s>'
            '<point lat="%.7f" lon="%.7f" hae="%s" ce="%s" le="%s"/><detail>%s</detail></event>'
            % (quoteattr(uid), quoteattr(kind), quoteattr(how), quoteattr(stamp(now)), quoteattr(stamp(now)), quoteattr(stamp(stale)),
               lat, lon, UNKNOWN if hae is None else "%.1f" % hae, UNKNOWN if ce is None else "%.1f" % ce, UNKNOWN, detail)).encode("utf-8")


def node_event(n, label, now):
    """The marker for one mesh node, or None when it has no place to show."""
    corrected = n.get("pin_lat") is not None
    lat, lon = (n["pin_lat"], n["pin_lon"]) if corrected else (n.get("lat"), n.get("lon"))
    if lat is None or lon is None:
        return None
    ago = max(0, int(now - (n.get("last_heard") or now)))
    heard = "just now" if ago < 60 else "%d min ago" % (ago // 60) if ago < 3600 else "%d h ago" % (ago // 3600)
    ce = 10.0 if corrected else error_meters(n.get("precision"))
    if ce is None:
        return None                              # the node shares no position
    words = "%s; heard %s" % (label, heard)
    if corrected:
        words += "; position corrected by hand"
    elif ce > 10:
        words += "; position given to within about %s" % ("%.0f km" % (ce / 1000) if ce >= 1000 else "%.0f m" % ce)
    name = n.get("nickname") or n.get("long_name") or n.get("short_name") or n["node_id"][:12]
    detail = "<contact callsign=%s/>" % quoteattr(name)
    if n.get("battery") is not None:
        detail += '<status battery="%d"/>' % max(0, min(100, round(n["battery"])))
    detail += '<precisionlocation geopointsrc=%s altsrc="???"/><remarks>%s</remarks>' % (quoteattr("USER" if corrected else "GPS"), escape(words))
    return event("meshfu-%s-%s" % (n["radio_id"], n["node_id"].lstrip("!")), "a-f-G-U-C", lat, lon, now, now + STALE_S, detail,
                 how="h-e" if corrected else "m-g", hae=None if corrected else n.get("alt"), ce=ce)


def self_event(callsign, now, fix=None):
    """This server's own presence. A TAK server keeps a connection's other events only after one of these."""
    detail = ('<takv device="MeshFu" platform="meshfu" os="Linux" version=%s/><contact callsign=%s endpoint="*:-1:stcp"/><uid Droid=%s/>'
              '<__group name="Cyan" role="Team Member"/>' % (quoteattr(__version__), quoteattr(callsign), quoteattr(callsign)))
    return event("meshfu-server-" + callsign, "a-f-G-U-C", fix["lat"] if fix else 0.0, fix["lon"] if fix else 0.0, now, now + STALE_S, detail,
                 how="h-e" if fix else "h-g-i-g-o", ce=50.0 if fix else None)


def read_unit(xml):
    """One CoT event from a TAK user -> {uid, callsign, lat, lon, t, stale, team}, or None when it is not someone's own position."""
    if len(xml) > 65536 or b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        return None
    try:
        ev = ET.fromstring(xml)
    except ET.ParseError:
        return None
    pt, uid, kind = ev.find("point"), ev.get("uid") or "", ev.get("type") or ""
    if ev.tag != "event" or pt is None or not uid or not kind.startswith("a-") or uid.startswith("meshfu-"):
        return None
    try:
        lat, lon = float(pt.get("lat")), float(pt.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    contact, group = ev.find("detail/contact"), ev.find("detail/__group")
    return {"uid": uid[:120], "callsign": ((contact.get("callsign") if contact is not None else "") or uid)[:60], "lat": lat, "lon": lon, "kind": kind[:40],
            "t": time.time(), "stale": unstamp(ev.get("stale")) or time.time() + STALE_S, "team": (group.get("name") if group is not None else "") or ""}


# ---- drawings and markers
def argb(color, alpha=255):
    """'#rrggbb' -> the signed whole number TAK uses for a color."""
    try:
        v = (alpha << 24) | int(str(color).lstrip("#")[:6], 16)
    except ValueError:
        v = (alpha << 24) | 0xD0245A
    return v - (1 << 32) if v >= 1 << 31 else v


def color_of(value, default="#0b61d8"):
    try:
        return "#%06x" % (int(float(value)) & 0xFFFFFF)
    except (TypeError, ValueError):
        return default


def shape_event(uid, feature, now, stale=None):
    """One drawing as a CoT event: a point is a spot marker, a line or an area is a TAK drawing. None when it cannot be drawn."""
    g, p = feature.get("geometry") or {}, feature.get("properties") or {}
    name, color = str(p.get("name") or "Drawing")[:60], p.get("color") or "#d0245a"
    words = "; ".join(w for w in (p.get("kind_name"), p.get("note"), ("drawn by %s" % p["who"]) if p.get("who") else "") if w)
    tail = "<contact callsign=%s/><remarks>%s</remarks><archive/>" % (quoteattr(name), escape(words))
    stale = stale or now + SHAPE_STALE_S
    if g.get("type") == "Point":
        lon, lat = g["coordinates"][:2]
        c = argb(color)
        return event(uid, "b-m-p-s-m", lat, lon, now, stale, '<color argb="%d"/><usericon iconsetpath="COT_MAPPING_SPOTMAP/b-m-p-s-m/%d"/>%s' % (c, c, tail), how="h-g-i-g-o")
    pts = g.get("coordinates") if g.get("type") == "LineString" else (g.get("coordinates") or [[]])[0] if g.get("type") == "Polygon" else None
    if not pts or len(pts) < 2:
        return None
    area = g["type"] == "Polygon"
    ring = pts[:-1] if area and pts[0] == pts[-1] else pts
    lat, lon = sum(q[1] for q in ring) / len(ring), sum(q[0] for q in ring) / len(ring)
    links = "".join('<link point="%.7f,%.7f"/>' % (q[1], q[0]) for q in pts)
    detail = '%s<strokeColor value="%d"/><strokeWeight value="3.0"/><fillColor value="%d"/><labels_on value="true"/>%s' % (links, argb(color), argb(color, 0x40 if area else 0), tail)
    return event(uid, "u-d-f", lat, lon, now, stale, detail, how="h-e")


def delete_event(uid, now):
    """Tells TAK devices to take a drawing or marker off their maps."""
    return event("%s-gone-%d" % (uid, now), "t-x-d-d", 0.0, 0.0, now, now + 60, '<link uid=%s relation="none" type="none"/><__forcedelete/>' % quoteattr(uid), how="h-g-i-g-o")


def _circle(lat, lon, major, minor, angle, n=48):
    import math
    out, a = [], math.radians(angle)
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y = major * math.cos(t), minor * math.sin(t)
        east, north = x * math.sin(a) + y * math.cos(a), x * math.cos(a) - y * math.sin(a)
        out.append([lon + east / (111320 * max(0.01, math.cos(math.radians(lat)))), lat + north / 110540])
    return out + [out[0]]


def read_shape(xml):
    """A drawing or marker from a TAK user -> ("add", GeoJSON feature), ("remove", uid) or None."""
    if len(xml) > 262144 or b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        return None
    try:
        ev = ET.fromstring(xml)
    except ET.ParseError:
        return None
    uid, kind, detail, pt = ev.get("uid") or "", ev.get("type") or "", ev.find("detail"), ev.find("point")
    if ev.tag != "event" or not uid or detail is None:
        return None
    if kind == "t-x-d-d":
        link = detail.find("link")
        return ("remove", link.get("uid")[:120]) if link is not None and link.get("uid") else None
    if uid.startswith("meshfu-") or pt is None or not (kind.startswith("u-d-") or kind.startswith("b-m-p")):
        return None
    try:
        lat, lon = float(pt.get("lat")), float(pt.get("lon"))
        pts = []
        for link in detail.findall("link"):
            if link.get("point"):
                f = link.get("point").split(",")
                pts.append([float(f[1]), float(f[0])])
        ell = detail.find("shape/ellipse")
        if ell is not None:
            pts, closed = _circle(lat, lon, float(ell.get("major")), float(ell.get("minor")), float(ell.get("angle") or 0)), True
        else:
            closed = len(pts) >= 3 and (kind == "u-d-r" or pts[0] == pts[-1])
    except (TypeError, ValueError, IndexError):
        return None
    if any(not (-90 <= q[1] <= 90 and -180 <= q[0] <= 180) for q in pts) or len(pts) > 2000 or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if kind.startswith("b-m-p") or not pts:
        if kind.startswith("u-d-") or (lat == 0 and lon == 0):
            return None
        geometry = {"type": "Point", "coordinates": [lon, lat]}
    elif closed:
        geometry = {"type": "Polygon", "coordinates": [pts if pts[0] == pts[-1] else pts + [pts[0]]]}
    elif len(pts) >= 2:
        geometry = {"type": "LineString", "coordinates": pts}
    else:
        return None
    contact, remarks, stroke, col = detail.find("contact"), detail.find("remarks"), detail.find("strokeColor"), detail.find("color")
    color = color_of(stroke.get("value")) if stroke is not None else color_of(col.get("argb")) if col is not None else "#0b61d8"
    return ("add", {"type": "Feature", "geometry": geometry, "properties": {
        "uid": uid[:120], "name": ((contact.get("callsign") if contact is not None else "") or "TAK drawing")[:60], "note": ((remarks.text if remarks is not None else "") or "")[:500],
        "color": color, "kind": kind[:40], "t": time.time(), "stale": unstamp(ev.get("stale")) or time.time() + SHAPE_STALE_S}})


def split_events(buf):
    """Whole events at the front of a byte stream -> ([events], what is left)."""
    out = []
    while True:
        end = buf.find(b"</event>")
        if end < 0:
            return out, buf[-70000:]
        chunk, buf = buf[:end + 8], buf[end + 8:]
        start = chunk.find(b"<event")
        if start >= 0:
            out.append(chunk[start:])


class Tak:
    def __init__(self, cfg, store, radios, location):
        self.cfg, self.store, self.radios, self.location = cfg, store, radios, location
        self.conf = {k: (dict(v) if isinstance(v, dict) else v) for k, v in dict(DEFAULTS, **(store.pref("tak") or {})).items()}
        self.units, self.clients, self.note = {}, {}, {"serve": "", "relay": ""}
        self.shapes_in, self.drawings, self._beats, self._loop = {}, None, 0, None         # drawings: set by the app, gives the map's drawings as GeoJSON
        self._server, self._tasks, self._relay_writer = None, [], None
        self._said, self._last_to_mesh = set(), 0
        from .tak_certs import Certs
        import os
        self.certs = Certs(os.path.join(cfg.data_dir, "tak"))
        self.account = None                      # services/takserver.py, when MeshFu is a user of a standard TAK Server
        radios.hub.listeners.append(self._on_event)

    def view(self):
        now = time.time()
        self.units = {k: u for k, u in self.units.items() if u["stale"] > now}
        self.shapes_in = {k: f for k, f in self.shapes_in.items() if f["properties"]["stale"] > now}
        return {"shapes": self.conf.get("shapes", True), "shapes_in": list(self.shapes_in.values()),
                "callsign": self.conf["callsign"], "serve": self.conf["serve"], "relay": self.conf["relay"], "radios": self.conf["radios"], "note": self.note, "chat": self.conf["chat"], "share_self": self.conf.get("share_self", "exact"),
                "clients": [{"peer": c["peer"], "since": c["since"], "callsign": c.get("callsign", "")} for c in self.clients.values()], "units": list(self.units.values())}

    async def configure(self, body):
        if "callsign" in body:
            self.conf["callsign"] = "".join(c for c in str(body["callsign"]) if c.isalnum() or c in "-_ ")[:30] or "MeshFu"
        for part in ("serve", "relay"):
            if isinstance(body.get(part), dict):
                cur = dict(self.conf[part])
                for k, v in body[part].items():
                    if k in ("on", "tls"):
                        cur[k] = bool(v)
                    elif k == "port":
                        if not 1024 <= int(v) <= 65535:
                            raise ValueError("A port must be a number from 1024 to 65535.")
                        cur[k] = int(v)
                    elif k == "host" and part == "relay":
                        cur[k] = str(v or "").strip()[:200]
                self.conf[part] = cur
        if isinstance(body.get("chat"), dict):
            c = dict(self.conf["chat"], **{k: body["chat"][k] for k in ("mode", "radio", "channel") if k in body["chat"]})
            if c["mode"] not in ("off", "out", "both"):
                raise ValueError("Chat mode must be off, out or both.")
            c["channel"] = int(c.get("channel") or 0)
            self.conf["chat"] = c
        if "share_self" in body:
            if body["share_self"] not in ("exact", "1km", "10km", "off"):
                raise ValueError("Share the home base as exact, 1km, 10km or off.")
            self.conf["share_self"] = body["share_self"]
        if "shapes" in body:
            self.conf["shapes"] = bool(body["shapes"])
        if isinstance(body.get("radios"), dict):
            self.conf["radios"] = {str(k): True for k, v in body["radios"].items() if v}
        self.store.set_pref("tak", self.conf)
        await self.restart()

    # ---- life
    async def start(self):
        await self.restart()

    async def restart(self):
        await self.close()
        loop = asyncio.get_running_loop()
        self._loop = loop
        if self.conf["serve"]["on"]:
            try:
                ctx = None
                if self.conf["serve"].get("tls"):
                    self.certs.ensure([self.cfg.host])
                    ctx = self.certs.server_context()
                self._server = await asyncio.start_server(self._client, self.cfg.host, self.conf["serve"]["port"], ssl=ctx)
                self.note["serve"] = "Listening on %s port %d%s" % (self.cfg.host, self.conf["serve"]["port"], ", TLS: only devices with a certificate issued here" if ctx else ", plain TCP")
            except OSError as e:
                self.note["serve"] = "Could not listen on port %d: %s" % (self.conf["serve"]["port"], e)
        else:
            self.note["serve"] = ""
        if self.conf["relay"]["on"] and self.conf["relay"]["host"]:
            self._tasks.append(loop.create_task(self._relay()))
        else:
            self.note["relay"] = ""
        self._tasks.append(loop.create_task(self._beat()))

    async def close(self):
        for t in self._tasks:
            t.cancel()
        self._tasks = []
        if self._server:
            self._server.close()
            self._server = None
        for c in list(self.clients.values()):
            c["writer"].close()
        self.clients = {}

    # ---- what goes out
    def _shape_uid(self, drawing_id):
        return "meshfu-draw-%s-%s" % (self.conf["callsign"].replace(" ", "_"), drawing_id)

    def shape_events(self, now=None, only=None):
        """The map's drawings as events; only: just the drawing with that id."""
        if not self.conf.get("shapes", True) or not self.drawings:
            return []
        now, out = now or time.time(), []
        for f in self.drawings()["features"]:
            if only is None or f["id"] == only:
                ev = shape_event(self._shape_uid(f["id"]), f, now)
                if ev:
                    out.append(ev)
        return out

    def events(self, now=None, shapes=False):
        now = now or time.time()
        fix = self.location.best if self.location else None
        how = self.conf.get("share_self", "exact")
        if fix and how == "off":
            fix = None                               # TAK users see that MeshFu is there, not where
        elif fix and how != "exact":
            from .location import blur
            lat, lon = blur(fix["lat"], fix["lon"], {"1km": 1000, "10km": 10000}.get(how, 1000))
            fix = dict(fix, lat=lat, lon=lon)
        out = [self_event(self.conf["callsign"], now, fix)]
        for rid in self.conf["radios"]:
            radio = self.store.radio(rid)
            if not radio:
                continue
            for n in self.store.nodes(rid):
                if (n.get("last_heard") or 0) > now - 86400:
                    ev = node_event(n, radio["label"] or rid, now)
                    if ev:
                        out.append(ev)
        if shapes:
            out += self.shape_events(now)
        return out

    async def _send(self, writer, events):
        writer.write(b"".join(events))
        await asyncio.wait_for(writer.drain(), 10)

    async def _beat(self):
        while True:
            await asyncio.sleep(RESEND_S)
            self._beats += 1
            events = self.events(shapes=self._beats % SHAPES_EVERY == 0)
            for key, c in list(self.clients.items()):
                try:
                    await self._send(c["writer"], events)
                except Exception:
                    c["writer"].close()
                    self.clients.pop(key, None)
            if self._relay_writer:
                try:
                    await self._send(self._relay_writer, events)
                except Exception:
                    self._relay_writer = None

    # ---- chat
    def _on_event(self, radio_id, kind, data):
        if kind == "drawings" and data and self.conf.get("shapes", True) and (self.clients or self._relay_writer):
            now = time.time()
            evs = [delete_event(self._shape_uid(data["removed"]), now)] if data.get("removed") else self.shape_events(now, only=data.get("changed"))
            if evs and self._loop:
                asyncio.run_coroutine_threadsafe(self._say(evs), self._loop)       # drawings are saved off the event loop
            return
        c = self.conf["chat"]
        if kind != "message" or c["mode"] == "off" or radio_id != c["radio"] or not data or data.get("direction") != "rx":
            return
        if data.get("peer") is not None or data.get("channel") != c["channel"] or (data.get("text") or "").startswith("»"):
            return
        n = self.store.node(radio_id, data["from_id"]) if data.get("from_id") else None
        who = (n or {}).get("nickname") or (n or {}).get("long_name") or data.get("from_name") or "someone"
        ev = chat_event("meshfu-server-" + self.conf["callsign"], self.conf["callsign"], data["id"], "%s: %s" % (who, data["text"]), time.time(), self.location.best if self.location else None)
        asyncio.get_running_loop().create_task(self._say([ev]))

    async def _say(self, events, skip=None):
        for key, cl in list(self.clients.items()):
            if cl is not skip:
                try:
                    await self._send(cl["writer"], events)
                except Exception:
                    pass
        if self._relay_writer:
            try:
                await self._send(self._relay_writer, events)
            except Exception:
                self._relay_writer = None

    async def _chat_in(self, xml):
        c = self.conf["chat"]
        got = read_chat(xml)
        if not got or c["mode"] != "both" or got[0] in self._said:
            return
        self._said.add(got[0])
        if len(self._said) > 2000:
            self._said.clear()
        now = time.time()
        if now - self._last_to_mesh < CHAT_GAP_S:
            self.note["chat"] = "A TAK message was dropped: more than one in %d s" % CHAT_GAP_S
            return
        self._last_to_mesh = now
        try:
            limit = self.radios.proc(c["radio"]).about.get("max_text") or 200
            await self.radios.send_text(c["radio"], to_mesh(got[1], got[2], limit), channel=c["channel"], relay="tak|%s" % got[1], automatic=True)
            self.note["chat"] = "Relayed a message from %s" % got[1]
        except Exception as e:
            self.note["chat"] = "A TAK message was not relayed: %s" % (str(e)[:100] or "error")

    # ---- what comes in
    def _take(self, xml, client=None):
        if b"b-t-f" in xml:
            asyncio.get_running_loop().create_task(self._chat_in(xml))
        if client is not None and len(self.clients) > 1 and len(xml) <= 65536:      # clients see each other, as through a TAK server
            asyncio.get_running_loop().create_task(self._forward(xml, client))
        got = read_shape(xml)
        if got:
            if got[0] == "remove":
                changed = self.shapes_in.pop(got[1], None) is not None
            else:
                changed = len(self.shapes_in) < MAX_SHAPES_IN or got[1]["properties"]["uid"] in self.shapes_in
                if changed:
                    self.shapes_in[got[1]["properties"]["uid"]] = got[1]
            if changed:
                self.radios.hub.publish(None, "tak", {"shapes": len(self.shapes_in)})
            return
        u = read_unit(xml)
        if u:
            self.units[u["uid"]] = u
            if client is not None and not client.get("callsign"):
                client["callsign"] = u["callsign"]
            self.radios.hub.publish(None, "tak", {"unit": u})

    async def _forward(self, xml, sender):
        for cl in list(self.clients.values()):
            if cl is not sender:
                try:
                    await self._send(cl["writer"], [xml])
                except Exception:
                    pass

    def package(self, name):
        port = self.conf["serve"]["port"]
        self.certs.ensure([self.cfg.host])
        return self.certs.client_package(name, self.cfg.host, port)

    async def _read(self, reader, client=None):
        buf = b""
        while True:
            data = await reader.read(8192)
            if not data:
                return
            events, buf = split_events(buf + data)
            for xml in events:
                self._take(xml, client)

    async def _client(self, reader, writer):
        peer = "%s:%s" % writer.get_extra_info("peername")[:2]
        client = self.clients[peer] = {"peer": peer, "since": time.time(), "writer": writer}
        self.radios.hub.publish(None, "tak", {"clients": len(self.clients)})
        try:
            await self._send(writer, self.events(shapes=True))
            await self._read(reader, client)
        except Exception:
            pass
        finally:
            writer.close()
            self.clients.pop(peer, None)
            self.radios.hub.publish(None, "tak", {"clients": len(self.clients)})

    async def _relay(self):
        r = self.conf["relay"]
        while True:
            try:
                ctx, check = (ssl.create_default_context() if r.get("tls") else None), None
                acct = self.account
                if r.get("tls") and acct is not None and acct.has_cert() and acct.conf()["host"] == r["host"]:
                    ctx, check = acct.stream_context()          # a standard TAK Server: our certificate, and its certificate checked our way
                reader, writer = await asyncio.wait_for(asyncio.open_connection(r["host"], r["port"], ssl=ctx, server_hostname=r["host"] if ctx else None), 15)
                if check:
                    check(writer.get_extra_info("ssl_object"))
                await asyncio.sleep(1)           # some servers ignore a client that speaks in its first instant
                first = self.events(shapes=True)
                await self._send(writer, first[:1])          # who we are, alone: FreeTAKServer reads a new connection's first packet as exactly one event
                await asyncio.sleep(1.5)
                await self._send(writer, first[1:])
                self._relay_writer, self.note["relay"] = writer, "Connected to %s port %d" % (r["host"], r["port"])
                await self._read(reader)
                raise ConnectionError("the server closed the connection")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._relay_writer = None
                self.note["relay"] = "Not connected to %s port %d: %s" % (r["host"], r["port"], str(e)[:100] or e.__class__.__name__)
            await asyncio.sleep(20)
