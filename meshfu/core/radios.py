"""What every part of the server uses to reach a radio: sending (through the airtime gate), and the channel lists.

Channel lists with keys live in memory only, as last read from each radio. A copy without keys is kept in the
database, so names are known while a radio is disconnected."""
import asyncio, time
from collections import deque

from ..drivers.base import RadioError


class Gate:
    """Airtime is scarce. Programs (bridges, schedules, gateways) may send only so many messages a minute on one
    radio; what a person types is counted but never refused."""

    def __init__(self, per_minute=20):
        self.per_minute, self._sent = per_minute, {}

    def ok(self, radio_id, automatic):
        now = time.time()
        times = self._sent.setdefault(radio_id, deque())
        while times and now - times[0] > 60:
            times.popleft()
        if automatic and len(times) >= self.per_minute:
            return False
        times.append(now)
        return True


class Radios:
    def __init__(self, store, host, hub, gate=None):
        self.store, self.host, self.hub, self.gate = store, host, hub, gate or Gate()
        self.on_channels = []           # fn(radio_id, rows with keys), called whenever a list is read
        self.is_dark = lambda: False    # set by the server: while dark, nothing is sent
        self.blocked = lambda radio_id, node_id: False     # set by the server: a blocked node's messages are not kept
        self.retry_after = 15           # seconds before a direct message refused for an unknown key is sent again
        self._retried = set()
        hub.listeners.append(self._on_event)

    def _on_event(self, radio_id, kind, m):
        """A first direct message to a Meshtastic node is often refused: the two radios have not exchanged keys yet.
        The refusal itself makes them do so, so the message is sent again once, by itself, a little later."""
        if kind != "message" or not m or m.get("direction") != "tx" or not m.get("peer") or m.get("relay") or m.get("emoji"):
            return
        if "PKI_UNKNOWN_PUBKEY" not in (m.get("ack") or "") or "sent again" in m["ack"] or m["id"] in self._retried:
            return
        self._retried.add(m["id"])
        if m.get("text") in getattr(self, "_again", ()):
            return                               # this one WAS the second try: leave it failed
        asyncio.get_running_loop().create_task(self._send_again(radio_id, m))

    async def _send_again(self, radio_id, m):
        await asyncio.sleep(self.retry_after)
        self._again = getattr(self, "_again", set()) | {m["text"]}
        try:
            await self.send_text(radio_id, m["text"], peer=m["peer"], reply_to=m.get("reply_to"))
            note = "failed: the other radio did not have this radio's key yet (PKI_UNKNOWN_PUBKEY); resent below"
        except RadioError as e:
            note = "failed: PKI_UNKNOWN_PUBKEY, and it could not be resent (%s)" % (str(e)[:60] or "error")
        self.store._run("UPDATE messages SET ack=? WHERE id=?", (note, m["id"]))
        self.hub.publish(radio_id, "message", self.store.message(m["id"]))
        await asyncio.sleep(120)
        self._again.discard(m["text"])

    def proc(self, radio_id):
        p = self.host.get(radio_id)
        if p is None:
            raise RadioError("Radio not found.")
        return p

    def record(self, radio_id, pkt):
        if pkt.get("dir") != "tx" and pkt.get("facts") and self.blocked(radio_id, pkt.get("src")):
            pkt = dict(pkt, facts=[f for f in pkt["facts"] if f.get("fact") != "message"])      # the packet stays in the log; what it said is not kept
        events = self.store.record_packet(radio_id, pkt)
        for kind, data in events:
            self.hub.publish(radio_id, kind, data)
        return events

    async def send_text(self, radio_id, text, channel=0, peer=None, reply_to=None, relay=None, automatic=False, emoji=False):
        """Send, store and announce. Returns the stored message row."""
        if self.is_dark():
            raise RadioError("MeshFu is dark. Go live to send.")
        p = self.proc(radio_id)
        if not self.gate.ok(radio_id, automatic):
            raise RadioError("Rate limit reached: more than %d automatic messages per minute on this radio." % self.gate.per_minute)
        channel = int(channel or 0)
        sent = await p.call("send_text", text=text, channel=channel, peer=peer, reply_to=reply_to, emoji=bool(emoji))
        events = self.record(radio_id, {
            "dir": "tx", "src": sent.get("from_id"), "dst": peer or "^all", "channel": None if peer else channel, "kind": "text", "packet_id": sent.get("packet_id"),
            "facts": [{"fact": "message", "direction": "tx", "channel": None if peer else channel, "peer": peer, "from_id": sent.get("from_id"),
                       "from_name": sent.get("from_name"), "text": text, "ack": sent.get("ack") or "pending", "reply_to": reply_to, "relay": relay, "emoji": bool(emoji)}]})
        return next(d for k, d in events if k == "message")

    async def send_file(self, radio_id, peer, name, data_b64, text=""):
        """Send a file to one peer, on a radio that can (see its `capabilities`). Stored as a message that names the file."""
        if self.is_dark():
            raise RadioError("MeshFu is dark. Go live to send.")
        p = self.proc(radio_id)
        if "send_file" not in (p.about.get("extras") or ()):
            raise RadioError("This type of radio does not support file transfer.")
        sent = await p.call("send_file", timeout=60, peer=peer, name=name, data_b64=data_b64, text=text)
        events = self.record(radio_id, {
            "dir": "tx", "src": sent.get("from_id"), "dst": peer, "channel": None, "kind": "file", "packet_id": sent.get("packet_id"),
            "facts": [{"fact": "message", "direction": "tx", "channel": None, "peer": peer, "from_id": sent.get("from_id"), "from_name": sent.get("from_name"),
                       "text": sent.get("text") or name, "ack": "pending"}]})
        return next(d for k, d in events if k == "message")

    # ---- channels
    @staticmethod
    def _public(rows):
        return [{k: c.get(k) for k in ("index", "name", "title", "private", "fp", "precision")} for c in rows if c.get("used")]

    def learned(self, radio_id, rows):
        """A list just read from the radio (with keys)."""
        self.proc(radio_id).channels = rows
        self.store.set_pref("chans:" + radio_id, self._public(rows))
        for fn in self.on_channels:
            fn(radio_id, rows)

    def channels(self, radio_id):
        """Without keys, as last read (also while the radio is disconnected)."""
        return self.store.pref("chans:" + radio_id) or []

    async def channels_fresh(self, radio_id, keys=False):
        rows = await self.proc(radio_id).call("channels", timeout=100)
        self.learned(radio_id, rows)
        return rows if keys else self._public(rows)

    async def set_channel(self, radio_id, index, name, key_b64, precision=None):
        rows = await self.proc(radio_id).call("set_channel", timeout=100, index=index, name=name, key_b64=key_b64, precision=precision)
        self.learned(radio_id, rows)
        self.hub.publish(radio_id, "channels", None)
        return rows

    async def clear_channel(self, radio_id, index, messages=False):
        p = self.proc(radio_id)
        rows = await p.call("clear_channel", timeout=100, index=index)
        if p.about.get("slots_shift"):
            self.store.shift_channels(radio_id, int(index))
        elif messages:
            self.store.delete_messages(radio_id, channel=int(index))
        self.learned(radio_id, rows)
        self.hub.publish(radio_id, "channels", None)
        self.hub.publish(radio_id, "cleared", {"channel": None, "peer": None})
        return rows
