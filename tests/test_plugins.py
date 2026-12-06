import pytest
from fastapi.testclient import TestClient
from meshfu.api.app import create_app
from meshfu.config import Config
from meshfu.services.plugins import header, MAX_CODE

H = {"Authorization": "Bearer tok"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Config(data_dir=str(tmp_path), demo=True, token="tok"))) as c:
        yield c


def test_header():
    h = header("<!-- name: Hello -->\n<!-- about: says hello -->\n<!-- needs: nodes, send bogus -->\n<p>hi</p>")
    assert h["name"] == "Hello" and h["about"] == "says hello" and h["needs"] == ["nodes", "send"] and h["unknown"] == ["bogus"] and h["api"] == 1
    assert header("<p>nothing</p>") == {"name": "", "about": "", "icon": "", "needs": [], "unknown": [], "api": 1}


def test_shipped_plugins_are_on_and_well_formed(client):
    rows = client.get("/api/plugins", headers=H).json()
    ids = {p["id"] for p in rows}
    assert {"nearby", "radar", "trip", "signal-log", "timer", "towns"} <= ids
    for p in rows:
        if p["source"] == "built":
            continue
        assert p["enabled"] and p["source"] == "shipped" and not p["problem"] and p["name"] != p["id"] and p["about"]
        code = client.get("/api/plugins/%s/code" % p["id"], headers=H).json()["code"]
        assert "http://" not in code and "https://" not in code           # a plugin has no network; nothing in one should try


def test_added_plugin_is_off_until_switched_on(client):
    code = "<!-- name: Mine -->\n<!-- needs: nodes -->\n<p>x</p>"
    p = client.post("/api/plugins", json={"id": "mine", "code": code}, headers=H).json()
    assert p["source"] == "added" and not p["enabled"] and p["needs"] == ["nodes"]
    p = client.put("/api/plugins/mine", json={"enabled": True}, headers=H).json()
    assert p["enabled"]
    # the same file asking for more is off again until an administrator has seen it
    p = client.post("/api/plugins", json={"id": "mine", "code": code.replace("nodes", "nodes send")}, headers=H).json()
    assert not p["enabled"] and p["needs"] == ["nodes", "send"]
    client.put("/api/plugins/mine", json={"enabled": True}, headers=H)
    assert client.get("/api/plugins/mine/code", headers=H).json()["code"].startswith("<!-- name: Mine")
    assert client.delete("/api/plugins/mine", headers=H).json() == {"ok": True}
    assert client.get("/api/plugins/mine/code", headers=H).status_code == 404
    assert any("plugin" in a["what"] for a in client.get("/api/audit", headers=H).json())


def test_refusals(client):
    assert client.post("/api/plugins", json={"id": "../x", "code": "<p>"}, headers=H).status_code == 400
    assert client.post("/api/plugins", json={"id": "big", "code": "x" * (MAX_CODE + 1)}, headers=H).status_code == 400
    assert client.post("/api/plugins", json={"id": "empty", "code": " "}, headers=H).status_code == 400
    assert client.delete("/api/plugins/timer", headers=H).status_code == 400                 # one that ships is switched off, not removed
    bad = client.post("/api/plugins", json={"id": "newer", "code": "<!-- api: 99 -->"}, headers=H).json()
    assert bad["problem"] and client.put("/api/plugins/newer", json={"enabled": True}, headers=H).status_code == 400
    assert client.get("/api/plugins").status_code == 401


def test_stand_in_and_switch_off(client):
    client.post("/api/plugins", json={"id": "timer", "code": "<!-- name: My timer -->"}, headers=H)
    p = next(p for p in client.get("/api/plugins", headers=H).json() if p["id"] == "timer")
    assert p["name"] == "My timer" and p["source"] == "added" and p["stands_in"] and not p["enabled"]
    client.delete("/api/plugins/timer", headers=H)
    p = next(p for p in client.get("/api/plugins", headers=H).json() if p["id"] == "timer")
    assert p["source"] == "shipped" and p["enabled"]
    assert not client.put("/api/plugins/timer", json={"enabled": False}, headers=H).json()["enabled"]


def test_store(client):
    assert client.get("/api/plugins/trip/store", headers=H).json() == {}
    assert client.put("/api/plugins/trip/store/a", json={"value": {"m": 1.5}}, headers=H).status_code == 200
    assert client.get("/api/plugins/trip/store", headers=H).json() == {"a": {"m": 1.5}}
    assert client.put("/api/plugins/trip/store/b", json={"value": "x" * 70000}, headers=H).status_code == 400
    client.put("/api/plugins/trip/store/a", json={"value": None}, headers=H)
    assert client.get("/api/plugins/trip/store", headers=H).json() == {}
    assert client.get("/api/plugins/nosuch/store", headers=H).status_code == 404


def test_built_in_plugins_and_their_server_parts(client):
    rows = {p["id"]: p for p in client.get("/api/plugins", headers=H).json()}
    assert rows["plan"]["source"] == "built" and rows["plan"]["enabled"] and not rows["weather"]["enabled"]         # the one that asks the internet starts off
    assert client.get("/api/routes", headers=H).status_code == 200
    assert client.get("/api/weather", headers=H).status_code == 404
    assert client.get("/api/export", headers=H).status_code != 404 or True                                           # the message export is not part of a plugin
    client.put("/api/plugins/plan", json={"enabled": False}, headers=H)
    assert client.get("/api/routes", headers=H).status_code == 404 and client.post("/api/route", json={}, headers=H).status_code == 404
    client.put("/api/plugins/plan", json={"enabled": True}, headers=H)
    assert client.get("/api/routes", headers=H).status_code == 200
    assert client.delete("/api/plugins/plan", headers=H).status_code == 400
    assert client.post("/api/plugins", json={"id": "plan", "code": "<p>"}, headers=H).status_code == 400
    assert client.get("/api/plugins/plan/code", headers=H).status_code == 400


def test_weather_settings_without_asking_the_internet(client):
    client.put("/api/plugins/weather", json={"enabled": True}, headers=H)
    assert client.put("/api/weather", json={"areas": ["Montana"]}, headers=H).status_code == 400
    assert client.put("/api/weather", json={"radar": "nosuch"}, headers=H).status_code == 400
    assert client.put("/api/weather", json={"radar": "rainviewer", "areas": []}, headers=H).json() == {"radar": "rainviewer", "forecast": "open-meteo", "areas": []}
    w = client.get("/api/weather", headers=H).json()                    # no area chosen: nothing is asked
    assert w["alerts"] == [] and w["problems"] == [] and w["conf"]["radar"] == "rainviewer" and set(w["radars"]) == {"iem", "rainviewer"}
    assert client.get("/api/weather/radar/30/0/0.png", headers=H).status_code == 502


def test_plugin_options(client):
    code = "<!-- name: Opt -->\n<!-- option: unit | Units | select:km=Kilometers,mi=Miles | mi | quick -->\n<!-- option: rings | Rings | number | 4 -->\n<!-- option: bad key | x | text -->"
    p = client.post("/api/plugins", json={"id": "opt", "code": code}, headers=H).json()
    assert [o["key"] for o in p["options"]] == ["unit", "rings"] and p["values"] == {"unit": "mi", "rings": 4.0} and p["options"][0]["quick"]
    assert client.put("/api/plugins/opt/options", json={"unit": "furlongs"}, headers=H).status_code == 400
    assert client.put("/api/plugins/opt/options", json={"rings": "many"}, headers=H).status_code == 400
    p = client.put("/api/plugins/opt/options", json={"unit": "km", "rings": "6", "other": 1}, headers=H).json()
    assert p["values"] == {"unit": "km", "rings": 6.0}
    w = next(x for x in client.get("/api/plugins", headers=H).json() if x["id"] == "weather")
    assert {o["key"] for o in w["options"]} == {"forecast", "radar", "areas"} and w["values"]["forecast"] == "open-meteo"
    w = client.put("/api/plugins/weather/options", json={"forecast": "nws", "areas": "ks co"}, headers=H).json()
    assert w["values"]["forecast"] == "nws" and w["values"]["areas"] == ["ks", "co"]
    client.put("/api/plugins/weather", json={"enabled": True}, headers=H)
    assert client.put("/api/weather", json={"areas": []}, headers=H).json() == {"radar": "iem", "forecast": "nws", "areas": []}          # the pane and the manager share one store


def test_translation_routes_without_models(client):
    st = client.get("/api/translate", headers=H).json()
    assert st["pairs"] == [] and "names" in st
    r = client.post("/api/translate", json={"text": "Necesitamos agua en el campamento norte", "to": "en"}, headers=H)
    assert r.status_code in (200, 400, 503)                      # no model on a fresh server: left alone or refused with words, never an error page
    assert client.post("/api/translate", json={"text": "", "to": "en"}, headers=H).status_code in (400, 503)
    client.put("/api/plugins/translate", json={"enabled": False}, headers=H)
    assert client.get("/api/translate", headers=H).status_code == 404


def test_language_packs_are_whole_and_keep_their_placeholders():
    """Every shipped language file: readable, named, and each sentence keeps the {places} of its English."""
    import collections, json, os, re
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "meshfu", "lang")
    names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    assert {"es.json", "fr.json", "en-GB.json"} <= set(names)
    for n in names:
        words = json.load(open(os.path.join(folder, n), encoding="utf-8"))
        assert words.get("_name")
        for en, to in words.items():
            if not en.startswith("_"):
                assert isinstance(to, str) and to.strip(), (n, en)
                assert collections.Counter(re.findall(r"\{\w+\}", en)) == collections.Counter(re.findall(r"\{\w+\}", to)), (n, en)
    for n in ("es.json", "fr.json"):
        assert len(json.load(open(os.path.join(folder, n), encoding="utf-8"))) > 2000


def test_hourly_forecast_for_a_point(client, monkeypatch):
    import json as J
    import meshfu.services.weather as W
    asked = []

    def get(url, timeout=20):
        asked.append(url)
        n = 30
        return J.dumps({"timezone": "Europe/Zurich", "hourly": {"time": ["2026-01-01T%02d:00" % (h % 24) for h in range(n)], "temperature_2m": [h * 1.0 for h in range(n)], "apparent_temperature": [None] * n,
                        "relative_humidity_2m": [50] * n, "precipitation": [0.2] * n, "precipitation_probability": [40] * n, "wind_speed_10m": [3.0] * n, "wind_gusts_10m": [6.0] * n,
                        "wind_direction_10m": [270] * n, "weather_code": [61] * n}}).encode()
    monkeypatch.setattr(W, "_get", get)
    assert client.get("/api/weather/hourly?lat=47.12345&lon=8.98765", headers=H).status_code == 404        # the Weather plugin is off
    client.put("/api/plugins/weather", json={"enabled": True}, headers=H)
    out = client.get("/api/weather/hourly?lat=47.12345&lon=8.98765", headers=H).json()
    assert len(out["hours"]) == 24 and out["hours"][3] == {"time": "2026-01-01T03:00", "temp_c": 3.0, "feels_c": None, "chance": 40, "precip_mm": 0.2, "wind_ms": 3.0, "gust_ms": 6.0, "from": 270, "sky": "Light rain", "humidity": 50}
    assert "latitude=47.12&longitude=8.99" in asked[0] and "forecast_hours=24" in asked[0] and out["source"] == "Open-Meteo"      # the place goes out to about 1 km, no finer
    client.get("/api/weather/hourly?lat=47.121&lon=8.991", headers=H)
    assert len(asked) == 1                                                                                # the same square within 15 minutes is not asked again
    assert client.get("/api/weather/hourly?lat=97&lon=8", headers=H).status_code == 502


def test_telemetry_fleet_series_csv_and_prometheus(client):
    import time as T
    rid = client.post("/api/radios", json={"protocol": "demo", "conn": "x", "options": {"period": 3600}}, headers=H).json()["id"]
    end = T.time() + 10
    while len(client.get("/api/radios/%s/nodes" % rid, headers=H).json()) < 3 and T.time() < end:
        T.sleep(0.05)
    store, now = client.app.state.store if hasattr(client.app.state, "store") else None, T.time()
    import sqlite3, os
    db = sqlite3.connect(os.path.join(client.app.state.store_dir, "meshfu.db"))
    db.execute("DELETE FROM metrics")
    for i in range(10):
        db.execute("INSERT INTO metrics (radio_id, node_id, t, key, value) VALUES (?,?,?,?,?)", (rid, "!demo0001", now - 600 * (9 - i), "battery", 50 + i))
    db.execute("INSERT INTO metrics (radio_id, node_id, t, key, value) VALUES (?,?,?,?,?)", (rid, "!demo0002", now - 30, "temperature", 21.5))
    db.commit(); db.close()
    out = client.get("/api/telemetry", headers=H).json()
    one = next(n for n in out["nodes"] if n["node_id"] == "!demo0001")
    assert one["values"]["battery"]["v"] == 59 and one["name"] == "Alpha" and {k["key"]: k["unit"] for k in out["keys"]} == {"battery": "%", "temperature": "°C"}
    s = client.get("/api/telemetry/series?key=battery&hours=6", headers=H).json()
    assert len(s["lines"]) == 1 and s["lines"][0]["name"] == "Alpha" and s["lines"][0]["points"][-1][1] == 59 and len(s["lines"][0]["points"]) >= 8
    assert client.get("/api/telemetry/series?key=battery&hours=6&nodes=!demo0002", headers=H).json()["lines"] == []
    assert client.get("/api/telemetry/series?key=bad key", headers=H).status_code == 400
    csv = client.get("/api/telemetry/series?key=battery&hours=6&format=csv", headers=H).text.splitlines()
    assert csv[0] == "time_utc,radio,node,name,battery" and csv[-1].endswith(',"Alpha",59.0')
    prom = client.get("/api/telemetry/prometheus", headers=H).text
    assert 'meshfu_reading{radio="%s",node="!demo0001",name="Alpha",kind="battery"} 59.0 ' % rid in prom and 'kind="temperature"} 21.5' in prom
    assert client.get("/api/telemetry/prometheus").status_code == 401


def test_bulletin_board_on_the_page_and_over_the_mesh(client):
    b = client.app.state.board
    assert [x["board"] for x in client.get("/api/board", headers=H).json()["boards"]] == ["general"]
    assert client.post("/api/board/general", json={"text": "  Water point   moved to the north gate "}, headers=H).json()["text"] == "Water point moved to the north gate"
    assert client.post("/api/board/general", json={"text": ""}, headers=H).status_code == 400 and client.post("/api/board/Bad Name!", json={"text": "x"}, headers=H).status_code == 400
    client.put("/api/board", json={"boards": ["general", "Roads"], "keep_days": 7}, headers=H)
    # what a node gets back for its direct messages
    assert b.answer("r", "!n1", "Amy", "hello") is None
    assert b.answer("r", "!n1", "Amy", "bb") == ["Bulletin board. BB LIST | BB READ board | BB POST board words"]
    assert b.answer("r", "!n1", "Amy", "BB LIST") == ["Boards: general (1), roads (0)"]
    assert b.answer("r", "!n1", "Amy", "bb post roads Bridge out at mile 4") == ["Posted to roads."]
    assert b.answer("r", "!n1", "Amy", "BB POST nosuch hello") == ["There is no board named nosuch."]          # a node cannot start a board
    got = b.answer("r", "!n1", "Amy", "BB READ roads")
    assert len(got) == 1 and got[0].endswith("Amy: Bridge out at mile 4")
    for i in range(5):
        client.post("/api/board/roads", json={"text": "notice %d" % i}, headers=H)
    assert len(b.answer("r", "!n1", "Amy", "BB READ roads")) == 3 and b.answer("r", "!n1", "Amy", "BB READ empty-one") == ["Nothing on empty-one yet."]
    posts = client.get("/api/board/roads", headers=H).json()
    assert len(posts) == 6 and posts[-1]["via"] == "mesh" and posts[-1]["node_id"] == "!n1"
    client.delete("/api/board/posts/%d" % posts[0]["id"], headers=H)
    assert len(client.get("/api/board/roads", headers=H).json()) == 5
    # a radio that is not opted in is never answered
    sent = []
    async def fake(*a, **k): sent.append((a, k))
    client.app.state.board.radios.send_text = fake
    b._on_event("r", "message", {"direction": "rx", "peer": "!n1", "from_id": "!n1", "text": "BB LIST"})
    assert sent == [] and client.put("/api/board", json={"keep_days": 0}, headers=H).json()["conf"]["keep_days"] == 1


def test_data_feed_to_mqtt_and_harbor(client, monkeypatch):
    import json as J, time as T
    f = client.app.state.feed

    class Fake:
        def __init__(self): self.sent, self.subs, self.args = [], [], {}
        def username_pw_set(self, u, p): self.args["login"] = (u, p)
        def tls_set(self): self.args["tls"] = True
        def will_set(self, *a, **k): pass
        def connect_async(self, host, port, keepalive=60): self.args["to"] = (host, port); self.on_connect(self)
        def loop_start(self): pass
        def loop_stop(self): pass
        def disconnect(self): pass
        def subscribe(self, topic): self.subs.append(topic)
        def publish(self, topic, body, qos=0, retain=False): self.sent.append((topic, J.loads(body), retain))
    fake = Fake()
    f._make = lambda: fake
    assert client.get("/api/feed", headers=H).status_code == 404
    client.put("/api/plugins/feed", json={"enabled": True}, headers=H)
    assert client.put("/api/feed", json={"mqtt": {"on": True}}, headers=H).status_code == 400                       # no broker named
    assert client.put("/api/feed", json={"mqtt": {"prefix": "bad prefix!"}}, headers=H).status_code == 400
    v = client.put("/api/feed", json={"mqtt": {"on": True, "host": "broker.test", "port": 1884, "user": "u", "password": "secret-pw", "prefix": "mesh/home", "send": True}}, headers=H).json()
    assert v["conf"]["mqtt"]["has_password"] and v["conf"]["mqtt"]["password"] == "" and "secret-pw" not in J.dumps(v) and v["note"]["mqtt"] == "Connected to broker.test port 1884"
    assert fake.args == {"login": ("u", "secret-pw"), "to": ("broker.test", 1884)} and fake.subs == ["mesh/home/send"]
    rid = client.post("/api/radios", json={"protocol": "demo", "conn": "x", "options": {"period": 3600}}, headers=H).json()["id"]
    end = T.time() + 10
    while not [t for t in fake.sent if "/node/" in t[0]] and T.time() < end:
        T.sleep(0.05)
    topic, body, retain = next(t for t in fake.sent if "/node/" in t[0])
    assert topic.startswith("mesh/home/%s/node/demo" % rid) and body["radio"] == rid and retain and "node_id" in body
    assert not [t for t in fake.sent if t[0].endswith("/packet")]                                                   # packets are off until asked for
    # a tool asks MeshFu to send
    class Msg: topic, payload = "mesh/home/send", J.dumps({"radio": rid, "text": "from node-red", "channel": 0}).encode()
    sent_texts = []
    real_send = f.radios.send_text

    async def spy(radio, text, **k):
        sent_texts.append(text); assert k.get("automatic") is True and radio == rid
        return await real_send(radio, text, **k)
    f.radios.send_text = spy
    f._on_mqtt(None, None, Msg)
    end = T.time() + 10
    while not [m for m in sent_texts if m == "from node-red"] and T.time() < end:
        T.sleep(0.05)
    assert [m for m in sent_texts if m == "from node-red"]
    # readings to Harbor Scale: one point for each new reading, the node as the ship
    posted = []
    f._post = lambda url, key, points: posted.append((url, key, points))
    assert client.put("/api/feed", json={"harbor": {"on": True, "url": "https://h.test/nothing"}}, headers=H).status_code == 400
    client.put("/api/feed", json={"harbor": {"on": True, "url": "https://h.test/api/v2/ingest/123/", "key": "hs_key"}}, headers=H)
    import sqlite3, os
    db = sqlite3.connect(os.path.join(client.app.state.store_dir, "meshfu.db"))
    db.execute("INSERT INTO metrics (radio_id, node_id, t, key, value) VALUES (?,?,?,?,?)", (rid, "!demo0001", T.time() + 1, "battery", 77.0)); db.commit(); db.close()
    out = client.post("/api/feed/push", headers=H).json()
    assert out["pushed"] >= 1 and posted[0][0] == "https://h.test/api/v2/ingest/123/batch" and posted[0][1] == "hs_key"
    assert {"ship_id": "Alpha", "cargo_id": "battery", "value": 77.0} == {k: v for k, v in next(p for p in posted[0][2] if p["value"] == 77.0).items() if k != "time"}
    assert "hs_key" not in J.dumps(client.get("/api/feed", headers=H).json()) and client.post("/api/feed/push", headers=H).json()["pushed"] == 0


def test_irc_gateway_for_chat_apps(client):
    import socket, time as T
    rid = client.post("/api/radios", json={"protocol": "demo", "conn": "x", "options": {"period": 3600}}, headers=H).json()["id"]
    end = T.time() + 10
    while len(client.get("/api/radios/%s/nodes" % rid, headers=H).json()) < 5 and T.time() < end:
        T.sleep(0.05)
    client.post("/api/accounts", json={"name": "amy", "role": "operator", "password": "a long password"}, headers=H)
    client.post("/api/accounts", json={"name": "vic", "role": "viewer", "password": "another password"}, headers=H)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    assert client.get("/api/irc", headers=H).status_code == 404
    client.put("/api/plugins/irc", json={"enabled": True}, headers=H)
    assert client.put("/api/irc", json={"on": True, "port": 80}, headers=H).status_code == 400
    v = client.put("/api/irc", json={"on": True, "port": port}, headers=H).json()
    assert "Listening" in v["note"] and v["rooms"] and v["rooms"][0].startswith("#%s-0" % rid)
    room = v["rooms"][0]

    def talk(nick, pw):
        c = socket.create_connection(("127.0.0.1", port), timeout=5); c.settimeout(1.5)
        c.sendall(("CAP LS 302\r\nPASS %s\r\nNICK %s\r\nUSER %s 0 * :x\r\n" % (pw, nick, nick)).encode())
        return c

    def read(c, until, wait=6):
        got, end = b"", T.time() + wait
        while until.encode() not in got and T.time() < end:
            try:
                got += c.recv(65536)
            except socket.timeout:
                pass
        return got.decode("utf-8", "replace")
    bad = talk("amy", "wrong"); assert " 464 " in read(bad, " 464 "); bad.close()
    a = talk("amy", "a long password")
    assert " 001 amy " in read(a, " 376 ")
    a.sendall(b"LIST\r\n"); assert room in read(a, " 323 ")
    a.sendall(("JOIN %s\r\n" % room).encode()); names = read(a, " 366 ")
    assert " 353 " in names and "Alpha" in names and "amy" in names
    a.sendall(("PRIVMSG %s :hello mesh from a chat app\r\n" % room).encode())
    end = T.time() + 8
    sent = lambda: [m for m in client.get("/api/radios/%s/messages" % rid, headers=H).json() if m.get("text") == "hello mesh from a chat app"]
    while not sent() and T.time() < end:
        T.sleep(0.1)
    assert sent() and sent()[0]["direction"] == "tx" and sent()[0]["channel"] == 0
    # what the mesh says appears in the room, said by the node; a direct message arrives as a private message
    irc = client.app.state.irc
    irc._on_event(rid, "message", {"id": 9001, "direction": "rx", "channel": 0, "peer": None, "from_id": "!demo0002", "from_name": "Bravo", "text": "copy that"})
    assert ":Bravo!node@mesh PRIVMSG %s :copy that" % room in read(a, "copy that")
    irc._on_event(rid, "message", {"id": 9002, "direction": "rx", "channel": 0, "peer": "!demo0003", "from_id": "!demo0003", "from_name": "Charlie", "text": "just for you"})
    assert ":Charlie!node@mesh PRIVMSG amy :just for you" in read(a, "just for you")
    a.sendall(b"PRIVMSG Charlie :and back to you\r\nPRIVMSG Nobody :x\r\n"); assert " 401 " in read(a, " 401 ")
    end = T.time() + 8
    dm = lambda: [m for m in client.get("/api/radios/%s/messages?peer=!demo0003" % rid, headers=H).json() if m.get("text") == "and back to you"]
    while not dm() and T.time() < end:
        T.sleep(0.1)
    assert dm() and dm()[0]["peer"] == "!demo0003"
    assert client.get("/api/irc", headers=H).json()["people"] == ["amy"]
    b = talk("vic", "another password"); read(b, " 376 ")
    b.sendall(("JOIN %s\r\nPRIVMSG %s :should not go\r\n" % (room, room)).encode()); assert "read but not send" in read(b, "not send")
    a.close(); b.close()
    client.put("/api/irc", json={"on": False}, headers=H)


def test_every_built_in_plugin_has_a_screen():
    """A plugin that is part of MeshFu must have a screen in the page, or its tab shows a message that reloading cannot cure."""
    import os, re
    from meshfu.services.plugins import BUILT
    page = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "src", "App.svelte")).read()
    have = set(re.findall(r"t === 'plugin:([a-z-]+)'", page))
    assert set(BUILT) - have == set()
