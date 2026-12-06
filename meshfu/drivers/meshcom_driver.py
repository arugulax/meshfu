"""MeshCom, receive only.

MeshCom is an amateur radio LoRa mesh. MeshFu only listens to it: nothing is ever transmitted, so no license or
call sign is needed to use this. (Sending would need both, and is not built.)

A MeshCom node passes what it hears to other programs as small JSON messages over UDP ("EXTUDP", port 1799). The
node is set up to send them to this server's address (on the node: `--extudp on` and `--extudpip <this server>`).
Written meshcom:udp:PORT (the port to listen on; 1799 unless changed).

What arrives:
  {"type": "msg", "src": "CALL-1,RELAY-2", "dst": "*" | "<group number>" | "CALL-3", "msg": "text", "rssi", "snr", ...}
  {"type": "pos", "src": "CALL-1", "lat": 48.2, "lat_dir": "N", "long": 16.3, "long_dir": "E", "alt": 600, "batt": 87, ...}
  {"type": "tele", "src": "CALL-1", "temp", "hum", "press", ...}
In "src" the first call sign is the sender and the ones after it are the stations that relayed the packet.
"""
import json, re, socket, threading, time

from .base import Driver, RadioError

CALL = re.compile(r"^[A-Z0-9]{2,8}(-\d{1,2})?$")
TAIL = re.compile(r"\{\d{1,4}$")            # a message number some stations add to the end of the text


def parse_conn(conn):
    conn = (conn or "").strip()
    if conn.startswith("meshcom:udp:") and conn[12:].isdigit() and 1 <= int(conn[12:]) <= 65535:
        return int(conn[12:])
    raise RadioError("Enter the MeshCom source as meshcom:udp:PORT (usually meshcom:udp:1799).")


def read_json(d, now=None):
    """One EXTUDP message -> a packet for the core, or None."""
    if not isinstance(d, dict) or d.get("type") not in ("msg", "pos", "tele") or not isinstance(d.get("src"), str):
        return None
    path = [p.strip().upper() for p in d["src"].split(",") if p.strip()]
    if not path or not CALL.match(path[0]):
        return None
    src, hops = path[0], len(path) - 1
    num = lambda k: d[k] if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool) else None
    out = {"t": now or time.time(), "dir": "rx", "via": "radio", "src": src, "dst": "^all", "kind": {"msg": "text", "pos": "position", "tele": "telemetry"}[d["type"]],
           "packet_id": str(d.get("msg_id") or "") or None, "hops": hops, "snr": num("snr"), "rssi": num("rssi"), "info": {"relays": path[1:]} if hops else {},
           "facts": [{"fact": "node", "node_id": src, "long_name": src, "short_name": src.split("-")[0][-4:], "hw": ("MeshCom hw %s" % d["hw_id"]) if num("hw_id") is not None else "MeshCom",
                      "role": "MeshCom station", "snr": num("snr"), "rssi": num("rssi"), "hops": hops}]}
    if d["type"] == "msg":
        text = TAIL.sub("", str(d.get("msg") or "")).strip()
        dst = str(d.get("dst") or "*").strip().upper()
        if not text:
            return None
        if dst == "*" or dst.isdigit():
            out["channel"] = 0 if dst == "*" else min(int(dst), 99999)
            out["facts"].append({"fact": "message", "direction": "rx", "channel": out["channel"], "from_id": src, "from_name": src, "text": text})
        else:                                   # one station to another: logged, not shown as a conversation of ours
            out["dst"] = dst
            out["info"]["text"] = text[:200]
    elif d["type"] == "pos":
        lat, lon = num("lat"), num("long")
        if lat is not None and lon is not None:
            lat = -abs(lat) if str(d.get("lat_dir") or "").upper() == "S" else lat
            lon = -abs(lon) if str(d.get("long_dir") or "").upper() == "W" else lon
            if abs(lat) <= 90 and abs(lon) <= 180 and (lat, lon) != (0, 0):
                out["facts"].append({"fact": "position", "node_id": src, "lat": lat, "lon": lon, "alt": num("alt"), "precision": 32})
        if num("batt") is not None:
            out["facts"].append({"fact": "node", "node_id": src, "battery": max(0, min(100, num("batt")))})
    else:
        values = {k: num(k) for k in ("temp", "hum", "press", "temp2", "qnh", "gasres", "co2") if num(k) is not None}
        if not values:
            return None
        out["facts"].append({"fact": "metric", "node_id": src, "values": values})
    return out


class MeshComDriver(Driver):
    protocol, title, mark = "meshcom", "MeshCom (receive only)", "MC"
    capabilities = ("receive_only", "channels")
    max_text = 0

    def start(self):
        self.port = parse_conn(self.conn)
        self.me = {"id": "meshcom-listener", "name": "MeshCom listener"}
        self.groups = {0}
        self.set_state("connecting")
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind(("0.0.0.0", self.port))
            self.sock.settimeout(2)
        except OSError as e:
            raise RadioError("UDP port %d could not be opened: %s" % (self.port, e))
        self.alive = True
        threading.Thread(target=self._listen, daemon=True).start()
        self.set_state("connected")

    def stop(self):
        self.alive = False
        self.set_state("disconnected")

    def _listen(self):
        while self.alive:
            try:
                data, _ = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                pkt = read_json(json.loads(data.decode("utf-8", "replace")))
            except ValueError:
                continue
            if pkt:
                if pkt.get("channel") is not None and pkt["channel"] not in self.groups:
                    self.groups.add(pkt["channel"])
                    self.emit("channels", None)
                self.emit("packet", pkt)

    def channels(self):
        return [{"index": g, "used": True, "name": "All stations (*)" if g == 0 else "Group %d" % g, "primary": g == 0, "private": False, "key_b64": "", "fp": "", "precision": None, "title": ""}
                for g in sorted(self.groups)]

    def send_text(self, *a, **k):
        raise RadioError("MeshCom is receive-only in MeshFu. Transmitting on it needs an amateur radio license and call sign.")
