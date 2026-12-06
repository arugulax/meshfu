"""The Data feed plugin: what MeshFu hears, handed to other tools as it happens.

MQTT   Every message, packet and node update is published to a broker you name, as JSON, under
       <prefix>/<radio>/message, <prefix>/<radio>/packet and <prefix>/<radio>/node/<node id>. Node-RED, Home
       Assistant, Grafana (through MQTT or a database fed by Node-RED) and scripts read it from there. If you
       allow it, a tool can also send: publish {"radio": "...", "text": "...", "channel": 0} or {"radio", "text",
       "to": "<node id>"} to <prefix>/send. Sends go out as automatic messages, through the radio's airtime limit.
Harbor Scale (was Telemetry Harbor)
       Every few minutes the new readings (battery, voltage, temperature...) are pushed to your harbor's batch
       address: one point for each reading, with the node as the "ship" and the kind of reading as the "cargo".

Nothing is sent anywhere until an administrator turns a feed on and says where to. Passwords and keys are kept
encrypted. While MeshFu is dark, nothing is published or pushed.
"""
import asyncio, json, re, threading, time, urllib.request

DEFAULTS = {"mqtt": {"on": False, "host": "", "port": 1883, "tls": False, "user": "", "password": "", "prefix": "meshfu", "send": False, "kinds": {"message": True, "packet": False, "node": True}},
            "harbor": {"on": False, "url": "", "key": "", "minutes": 5}}
PREFIX = re.compile(r"^[A-Za-z0-9_-]{1,40}(/[A-Za-z0-9_-]{1,40}){0,3}$")
KEEP = ("id", "t", "direction", "channel", "peer", "from_id", "from_name", "text", "snr", "hops", "via", "radio_id", "node_id", "long_name", "short_name", "nickname", "lat", "lon", "alt", "battery",
        "voltage", "last_heard", "hw", "role", "kind", "src", "dst", "rssi", "bytes", "dir", "packet_id", "emoji", "reply_to")


class FeedError(Exception):
    pass


class Feed:
    def __init__(self, store, radios, vault, is_dark=lambda: False, on=lambda: True, client=None, post=None):
        self.store, self.radios, self.vault, self.is_dark, self.on = store, radios, vault, is_dark, on
        self._make, self._post = client, post or self._http_post
        self._client, self._loop, self._task = None, None, None
        self.note = {"mqtt": "", "harbor": ""}
        self.count = {"published": 0, "received": 0, "pushed": 0}
        self._pushed_to = time.time()
        self._lock = threading.Lock()
        radios.hub.listeners.append(self._on_event)

    # ---- settings
    def conf(self):
        saved = self.store.pref("feed") or {}
        return {k: dict(v, **(saved.get(k) or {})) for k, v in DEFAULTS.items()}

    def view(self):
        c = self.conf()
        c["mqtt"] = dict(c["mqtt"], password="", has_password=bool(c["mqtt"]["password"]))
        c["harbor"] = dict(c["harbor"], key="", has_key=bool(c["harbor"]["key"]))
        return {"conf": c, "note": self.note, "count": self.count}

    def set_conf(self, body):
        c = self.conf()
        if isinstance(body.get("mqtt"), dict):
            m, b = c["mqtt"], body["mqtt"]
            for k in ("on", "tls", "send"):
                if k in b:
                    m[k] = bool(b[k])
            if "host" in b:
                m["host"] = str(b["host"] or "").strip()[:200]
            if "port" in b:
                try:
                    m["port"] = int(b["port"])
                    assert 1 <= m["port"] <= 65535
                except (TypeError, ValueError, AssertionError):
                    raise FeedError("A port is a number from 1 to 65535.")
            if "user" in b:
                m["user"] = str(b["user"] or "")[:100]
            if b.get("password"):
                m["password"] = self.vault.seal(str(b["password"])[:200])
            if "prefix" in b:
                if not PREFIX.match(str(b["prefix"] or "")):
                    raise FeedError("The topic prefix is letters, digits, dashes and underscores, with at most three slashes inside it.")
                m["prefix"] = str(b["prefix"])
            if isinstance(b.get("kinds"), dict):
                m["kinds"] = {k: bool(b["kinds"].get(k, m["kinds"].get(k))) for k in DEFAULTS["mqtt"]["kinds"]}
            if m["on"] and not m["host"]:
                raise FeedError("Give the address of the MQTT broker.")
        if isinstance(body.get("harbor"), dict):
            h, b = c["harbor"], body["harbor"]
            if "on" in b:
                h["on"] = bool(b["on"])
            if "url" in b:
                url = str(b["url"] or "").strip().rstrip("/")
                if url and not re.match(r"^https?://[^\s]+/ingest/[^\s/]+$", url):
                    raise FeedError("Give your harbor's address as the service shows it, ending in /ingest/ and the harbor's ID.")
                h["url"] = url
            if b.get("key"):
                h["key"] = self.vault.seal(str(b["key"])[:300])
            if "minutes" in b:
                h["minutes"] = max(1, min(60, int(b["minutes"] or 5)))
            if h["on"] and not (h["url"] and h["key"]):
                raise FeedError("Give the harbor's address and its key.")
        self.store.set_pref("feed", c)
        self.restart()
        return self.view()

    # ---- life
    def start(self):
        self._loop = asyncio.get_running_loop()
        self._task = self._loop.create_task(self._harbor_loop())
        self.restart()

    def close(self):
        if self._task:
            self._task.cancel()
        self._stop_mqtt()

    def _stop_mqtt(self):
        with self._lock:
            c, self._client = self._client, None
        if c:
            try:
                c.loop_stop()
                c.disconnect()
            except Exception:
                pass

    def restart(self):
        self._stop_mqtt()
        m = self.conf()["mqtt"]
        if not (m["on"] and m["host"] and self.on()):
            self.note["mqtt"] = ""
            return
        try:
            if self._make:
                c = self._make()
            else:
                import paho.mqtt.client as mqtt
                try:
                    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="meshfu-feed-%d" % (time.time() % 100000))
                except AttributeError:                      # older paho
                    c = mqtt.Client(client_id="meshfu-feed-%d" % (time.time() % 100000))
            if m["user"]:
                c.username_pw_set(m["user"], self.vault.open(m["password"]) if m["password"] else None)
            if m["tls"]:
                c.tls_set()
            prefix = m["prefix"]

            def connected(client, *_a):
                self.note["mqtt"] = "Connected to %s port %d" % (m["host"], m["port"])
                if m["send"]:
                    client.subscribe(prefix + "/send")

            def lost(*_a):
                self.note["mqtt"] = "Not connected to %s port %d; trying again" % (m["host"], m["port"])
            c.on_connect, c.on_disconnect, c.on_message = connected, lost, self._on_mqtt
            c.will_set(prefix + "/status", "offline", retain=True)
            self.note["mqtt"] = "Connecting to %s port %d…" % (m["host"], m["port"])
            c.connect_async(m["host"], m["port"], keepalive=60)
            c.loop_start()
            with self._lock:
                self._client = c
        except Exception as e:
            self.note["mqtt"] = "The MQTT feed could not start: %s" % (str(e)[:120] or e.__class__.__name__)

    # ---- out
    def _on_event(self, radio_id, kind, data):
        c = self._client
        if not c or not radio_id or not isinstance(data, dict) or self.is_dark() or not self.on():
            return
        m = self.conf()["mqtt"]
        if not m["kinds"].get(kind):
            return
        body = {k: data[k] for k in KEEP if data.get(k) is not None}
        body["radio"] = radio_id
        topic = "%s/%s/%s" % (m["prefix"], radio_id, kind) + ("/" + str(data.get("node_id")).lstrip("!") if kind == "node" and data.get("node_id") else "")
        try:
            c.publish(topic, json.dumps(body, default=str), qos=0, retain=(kind == "node"))
            self.count["published"] += 1
        except Exception:
            pass

    # ---- in
    def _on_mqtt(self, _client, _userdata, msg):
        m = self.conf()["mqtt"]
        if not m["send"] or msg.topic != m["prefix"] + "/send" or self.is_dark() or not self._loop:
            return
        try:
            b = json.loads(msg.payload.decode("utf-8"))
            radio, text = str(b["radio"]), " ".join(str(b["text"]).split())[:200]
            assert text
        except (ValueError, KeyError, AssertionError, UnicodeDecodeError):
            self.note["mqtt_in"] = "A send request was not readable: it needs radio and text."
            return
        self.count["received"] += 1
        asyncio.run_coroutine_threadsafe(self._send(radio, text, b.get("to"), b.get("channel")), self._loop)

    async def _send(self, radio, text, to, channel):
        try:
            if to:
                await self.radios.send_text(radio, text, peer=str(to), automatic=True)
            else:
                await self.radios.send_text(radio, text, channel=int(channel or 0), automatic=True)
            self.note["mqtt_in"] = "Sent a message asked for over MQTT."
        except Exception as e:
            self.note["mqtt_in"] = "A message asked for over MQTT was not sent: %s" % (str(e)[:120] or e.__class__.__name__)

    # ---- Harbor Scale
    @staticmethod
    def _http_post(url, key, points):
        req = urllib.request.Request(url, data=json.dumps(points).encode(), method="POST", headers={"Content-Type": "application/json", "X-API-Key": key, "User-Agent": "MeshFu (data feed)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status

    def harbor_points(self, since, limit=2000):
        names = {}
        out, newest = [], since
        for m in self.store._all("SELECT radio_id, node_id, t, key, value FROM metrics WHERE t>? ORDER BY t LIMIT ?", (since, limit)):
            if m["radio_id"] not in names:
                names[m["radio_id"]] = {n["node_id"]: n.get("nickname") or n.get("long_name") or n["node_id"] for n in self.store.nodes(m["radio_id"])}
            ship = re.sub(r"[^A-Za-z0-9_.-]+", "-", names[m["radio_id"]].get(m["node_id"], m["node_id"])).strip("-")[:60] or m["node_id"].lstrip("!")
            out.append({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(m["t"])), "ship_id": ship, "cargo_id": m["key"], "value": m["value"]})
            newest = max(newest, m["t"])
        return out, newest

    async def push_now(self):
        h = self.conf()["harbor"]
        if not (h["url"] and h["key"]):
            raise FeedError("Give the harbor's address and its key first.")
        if self.is_dark():
            raise FeedError("MeshFu is dark: nothing is sent out.")
        points, newest = self.harbor_points(self._pushed_to)
        if not points:
            self.note["harbor"] = "No new readings since the last push."
            return 0
        try:
            for i in range(0, len(points), 500):
                await asyncio.to_thread(self._post, h["url"] + "/batch", self.vault.open(h["key"]), points[i:i + 500])
        except Exception as e:
            self.note["harbor"] = "The push failed: %s" % (str(e)[:140] or e.__class__.__name__)
            raise FeedError(self.note["harbor"])
        self._pushed_to = newest
        self.count["pushed"] += len(points)
        self.note["harbor"] = "Pushed %d readings at %s." % (len(points), time.strftime("%H:%M"))
        return len(points)

    async def _harbor_loop(self):
        while True:
            h = self.conf()["harbor"]
            await asyncio.sleep(60 * h["minutes"])
            if h["on"] and self.on() and not self.is_dark():
                try:
                    await self.push_now()
                except FeedError:
                    pass
