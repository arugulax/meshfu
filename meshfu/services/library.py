"""The key library: private channels kept by name and key, so the same channel can be written to another radio or
handed to a phone as a QR code. Every private channel met on a radio is added by itself; one taken out by hand
stays out until it is added again by hand."""
import base64, time
from urllib.parse import quote

from ..drivers.base import RadioError, fingerprint


def share_links(name, key):
    """How each network's own app is handed a channel: [{kind, label, url, note}]. The link holds the key."""
    out = []
    try:
        from meshtastic.protobuf import apponly_pb2
        cs = apponly_pb2.ChannelSet()
        ch = cs.settings.add()
        ch.name, ch.psk = name.encode()[:11].decode("utf-8", "ignore"), bytes(key)
        data = base64.urlsafe_b64encode(cs.SerializeToString()).decode().rstrip("=")
        out.append({"kind": "meshtastic", "label": "Meshtastic", "url": "https://meshtastic.org/e/?add=true#" + data,
                    "note": "Scan with the Meshtastic app and choose to add the channel. Older versions of the app may offer to replace all channels instead. Do not accept that."
                            + (" Meshtastic names are at most 11 characters, so this one is cut short." if len(name.encode()) > 11 else "")})
    except ImportError:
        pass
    if len(key) == 16:
        out.append({"kind": "meshcore", "label": "MeshCore", "url": "meshcore://channel/add?name=%s&secret=%s" % (quote(name, safe=""), bytes(key).hex()),
                    "note": "Scan with the MeshCore app."})
    return out


def qr_svg(text):
    """A QR code as an SVG picture, drawn here so that the key is not handed to any other service."""
    import qrcode, qrcode.image.svg
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4, image_factory=qrcode.image.svg.SvgPathImage)
    q.add_data(text)
    q.make(fit=True)
    return q.make_image().to_string(encoding="unicode")


def key_of(key_b64):
    try:
        return base64.b64decode(key_b64 or "", validate=True)
    except Exception:
        raise RadioError("The key is not valid base64.")


class Library:
    def __init__(self, store, vault):
        self.store, self.vault = store, vault
        for r in store._all("SELECT id, key_b64 FROM channel_lib"):          # encrypt anything stored before encryption
            if not r["key_b64"].startswith(vault.MARK):
                store._run("UPDATE channel_lib SET key_b64=? WHERE id=?", (vault.seal(r["key_b64"]), r["id"]))

    def _rows(self, where="", args=()):
        rows = self.store._all("SELECT * FROM channel_lib " + where + " ORDER BY name", args)
        for r in rows:
            r["key_b64"] = self.vault.open(r["key_b64"])
        return rows

    def list(self, keys=True):
        rows = self._rows()
        for r in rows:
            r["fp"] = fingerprint(key_of(r["key_b64"]))
            if not keys:
                del r["key_b64"]
        return rows

    def get(self, lib_id):
        rows = self._rows("WHERE id=?", (lib_id,))
        return rows[0] if rows else None

    def _has(self, name, key_b64):
        return any(r["name"] == name and r["key_b64"] == key_b64 for r in self._rows("WHERE name=?", (name,)))

    def add(self, name, key_b64, notes=""):
        name = (name or "").strip()
        if not name or len(key_of(key_b64)) not in (16, 32):
            raise RadioError("A key library entry requires a name and a 16- or 32-byte key.")
        if not self._has(name[:31], key_b64):
            self.store._run("INSERT INTO channel_lib (name, key_b64, notes, created) VALUES (?,?,?,?)", (name[:31], self.vault.seal(key_b64), notes, time.time()))
        mark = fingerprint(key_of(key_b64)) + "|" + name[:31]
        self.store.set_pref("lib:forgotten", [m for m in self.store.pref("lib:forgotten") or [] if m != mark])

    def remove(self, lib_id):
        row = self.get(lib_id)
        if row:                                  # taken out by hand: not put back the next time a radio carries it
            mark = fingerprint(key_of(row["key_b64"])) + "|" + row["name"]
            self.store.set_pref("lib:forgotten", sorted(set(self.store.pref("lib:forgotten") or []) | {mark}))
            self.store._run("DELETE FROM channel_lib WHERE id=?", (lib_id,))

    def remember(self, radio_id, rows):
        """Called with every channel list read from a radio."""
        gone = set(self.store.pref("lib:forgotten") or [])
        radio = self.store.radio(radio_id) or {}
        for c in rows:
            name = (c.get("name") or "").strip()[:31]
            if not (c.get("used") and c.get("private") and name and c.get("key_b64")):
                continue
            try:
                key = key_of(c["key_b64"])
            except RadioError:
                continue
            if len(key) in (16, 32) and fingerprint(key) + "|" + name not in gone and not self._has(name, c["key_b64"]):
                self.store._run("INSERT INTO channel_lib (name, key_b64, notes, created) VALUES (?,?,?,?)",
                                (name, self.vault.seal(c["key_b64"]), "Found on %s, %s" % (radio.get("label") or radio_id, time.strftime("%Y-%m-%d")), time.time()))

    def share(self, lib_id):
        row = self.get(lib_id)
        if not row:
            return None
        return {"name": row["name"], "links": [dict(x, svg=qr_svg(x["url"])) for x in share_links(row["name"], key_of(row["key_b64"]))]}
