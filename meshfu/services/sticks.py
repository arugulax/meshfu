"""USB transceivers: a bare LoRa radio chip on a USB adapter, with no firmware of its own. Such a stick speaks
whichever protocol the program driving it speaks (meshtasticd for Meshtastic, a MeshCore repeater with a companion
port for MeshCore), so "which protocol does this stick run" is a choice made on this computer, at setup.

This program does not drive the chip itself. A small settings file (sticks.json in the data folder, or the file
named by MULTIMESH_STICKS) says which USB devices are transceivers, what command puts one on each protocol, and
where the resulting radio is then reached:

    {
      "usb_ids": ["1a86:5512"],
      "protocols": {
        "meshtastic": {"command": ["sudo", "-n", "/usr/local/sbin/stick-mode", "meshtastic", "{serial}"], "conn": "tcp:127.0.0.1"},
        "meshcore":   {"command": ["sudo", "-n", "/usr/local/sbin/stick-mode", "meshcore", "{serial}"],   "conn": "tcp:127.0.0.1:5000"}
      }
    }

"{serial}" in a command or a conn is replaced by the stick's USB serial number. Each stick gets one radio per
protocol it has been used with (so each keeps its own history); only the one for the chosen protocol is connected."""
import asyncio, json, os, re

from ..drivers.base import RadioError

SERIAL_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def load_profile(path):
    """The settings file, checked; None when there is none."""
    if not path or not os.path.isfile(path):
        return None
    try:
        p = json.load(open(path))
        ids = [str(i).lower() for i in p["usb_ids"]]
        protos = {}
        for name, spec in p["protocols"].items():
            if not (isinstance(spec.get("command"), list) and spec["command"] and isinstance(spec.get("conn"), str)):
                raise ValueError("Protocol %s needs a command (a list) and a conn." % name)
            protos[str(name)] = {"command": [str(c) for c in spec["command"]], "conn": spec["conn"]}
        return {"usb_ids": ids, "protocols": protos}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise RadioError("The transceiver settings file %s is invalid: %s" % (path, e))


def scan_usb(usb_ids, root="/sys/bus/usb/devices"):
    """[{serial, usb_id, product, port}] for the plugged-in devices whose vendor:product is in usb_ids."""
    out = []

    def read(d, f):
        try:
            return open(os.path.join(root, d, f)).read().strip()
        except OSError:
            return ""

    for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        usb_id = ("%s:%s" % (read(d, "idVendor"), read(d, "idProduct"))).lower()
        if usb_id in usb_ids:
            serial = read(d, "serial") or d          # a stick with no serial number goes by its port
            if SERIAL_OK.match(serial):
                out.append({"serial": serial, "usb_id": usb_id, "product": read(d, "product"), "port": d})
    return out


class Sticks:
    def __init__(self, store, host, hub, profile, usb_root="/sys/bus/usb/devices"):
        self.store, self.host, self.hub, self.profile, self.usb_root = store, host, hub, profile, usb_root
        self._lock = asyncio.Lock()

    @property
    def enabled(self):
        return self.profile is not None

    def view(self):
        if not self.enabled:
            return {"enabled": False, "sticks": [], "protocols": []}
        sticks = scan_usb(self.profile["usb_ids"], self.usb_root)
        for s in sticks:
            s["protocol"] = self.store.pref("stick:" + s["serial"])
            s["radios"] = self.store._all("SELECT id, protocol, label FROM radios WHERE stick=? ORDER BY created", (s["serial"],))
        return {"enabled": True, "sticks": sticks, "protocols": list(self.profile["protocols"])}

    async def assign(self, serial, protocol, label=""):
        """Put the stick on a protocol and connect the radio for it. Returns the radio's id."""
        if not self.enabled:
            raise RadioError("USB transceivers are not configured on this server.")
        spec = self.profile["protocols"].get(protocol)
        if spec is None:
            raise RadioError("This server is not configured to run %s on a transceiver." % protocol)
        if not SERIAL_OK.match(serial or "") or serial not in [s["serial"] for s in scan_usb(self.profile["usb_ids"], self.usb_root)]:
            raise RadioError("That transceiver is not connected.")
        fill = lambda text: text.replace("{serial}", serial).replace("{protocol}", protocol)
        async with self._lock:
            # a stick serves one program at a time: let go of it before the other program takes it
            for r in self.store._all("SELECT id FROM radios WHERE stick=? AND protocol != ?", (serial, protocol)):
                self.store.update_radio(r["id"], enabled=0)
                if self.host.get(r["id"]):
                    await self.host.get(r["id"]).stop()
            cmd = [fill(c) for c in spec["command"]]
            try:
                proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
                out, _ = await asyncio.wait_for(proc.communicate(), 180)
            except (OSError, asyncio.TimeoutError) as e:
                raise RadioError("Could not switch to %s: %s" % (protocol, e or "timed out"))
            if proc.returncode != 0:
                raise RadioError("Switching to %s failed: %s" % (protocol, (out.decode("utf-8", "replace").strip() or "no message")[-300:]))
            self.store.set_pref("stick:" + serial, protocol)
            conn = fill(spec["conn"])
            mine = self.store._one("SELECT id FROM radios WHERE stick=? AND protocol=?", (serial, protocol))
            if mine:
                rid = mine["id"]
                self.store.update_radio(rid, conn=conn, enabled=1)
                if self.host.get(rid):
                    await self.host.remove(rid)
            else:
                rid = self.store.add_radio(protocol, conn, label or None)["id"]
                self.store._run("UPDATE radios SET stick=? WHERE id=?", (serial, rid))
            self.host.add(rid, protocol, conn).start()
        self.hub.publish(None, "radios", None)
        return rid
