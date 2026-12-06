"""Messages sent later, and messages sent again and again.

A message can be set to go out once at a chosen time, or every so often (at least every 15 minutes, at most twelve
repeating ones, each no longer than one packet). They go out only while the server runs: one whose time passed
while it was off is sent when it comes back if it is less than an hour late, and dropped otherwise. Every send
passes the radio's airtime gate."""
import asyncio, time

from ..drivers.base import RadioError

MIN_EVERY_S, MAX_REPEATING, LATE_S = 900, 12, 3600


class Scheduler:
    def __init__(self, store, radios):
        self.store, self.radios, self._task = store, radios, None

    def list(self):
        return self.store._all("SELECT * FROM scheduled ORDER BY at")

    def add(self, body, who):
        radio_id, text = str(body.get("radio") or ""), str(body.get("text") or "").strip()
        p = self.radios.proc(radio_id)
        if not text:
            raise RadioError("Nothing to send.")
        if len(text.encode()) > (p.about.get("max_text") or 200):
            raise RadioError("A scheduled message must fit in one packet.")
        every = int(body.get("every_s") or 0)
        if every and every < MIN_EVERY_S:
            raise RadioError("A repeating message can be sent at most once every 15 minutes.")
        if every and len([r for r in self.list() if r["every_s"]]) >= MAX_REPEATING:
            raise RadioError("The limit of %d repeating messages has been reached." % MAX_REPEATING)
        at = float(body.get("at") or 0) or time.time() + every
        if at < time.time() - 60:
            raise RadioError("That time is in the past.")
        peer = body.get("peer") or None
        self.store._run("INSERT INTO scheduled (radio_id, channel, peer, text, at, every_s, who, created) VALUES (?,?,?,?,?,?,?,?)",
                        (radio_id, None if peer else int(body.get("channel") or 0), peer, text, at, every, who, time.time()))
        self.radios.hub.publish(None, "scheduled", None)
        return self.list()

    def update(self, sid, body):
        if "enabled" in body:
            self.store._run("UPDATE scheduled SET enabled=? WHERE id=?", (1 if body["enabled"] else 0, sid))
        self.radios.hub.publish(None, "scheduled", None)
        return self.list()

    def remove(self, sid):
        self.store._run("DELETE FROM scheduled WHERE id=?", (sid,))
        self.radios.hub.publish(None, "scheduled", None)
        return self.list()

    def start(self):
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def close(self):
        if self._task:
            self._task.cancel()

    async def _loop(self):
        while True:
            await self.tick()
            await asyncio.sleep(5)

    async def tick(self, now=None):
        now = now or time.time()
        for r in self.store._all("SELECT * FROM scheduled WHERE enabled=1 AND at<=?", (now,)):
            if now - r["at"] > LATE_S:
                result = "dropped: the server was not running at the scheduled time"
            else:
                try:
                    await self.radios.send_text(r["radio_id"], r["text"], channel=r["channel"] or 0, peer=r["peer"], automatic=True)
                    result = "sent"
                except RadioError as e:
                    result = "not sent: %s" % (str(e)[:120] or "error")
            if r["every_s"]:
                nxt = r["at"]
                while nxt <= now:
                    nxt += r["every_s"]
                self.store._run("UPDATE scheduled SET at=?, last_t=?, last_result=? WHERE id=?", (nxt, now, result, r["id"]))
            else:
                self.store._run("UPDATE scheduled SET enabled=0, last_t=?, last_result=? WHERE id=?", (now, result, r["id"]))
            self.radios.hub.publish(None, "scheduled", None)
