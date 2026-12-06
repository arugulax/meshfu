import socket, time
import pytest
from fastapi.testclient import TestClient
from meshfu.api.app import create_app
from meshfu.config import Config
from meshfu.services.tak import error_meters, node_event, read_unit, split_events

H = {"Authorization": "Bearer tok"}
UNIT = (b'<?xml version="1.0"?><event version="2.0" uid="ANDROID-1" type="a-f-G-U-C" how="m-g" time="2026-01-01T00:00:00Z" start="2026-01-01T00:00:00Z" stale="2099-01-01T00:00:00Z">'
        b'<point lat="47.1" lon="8.1" hae="400" ce="5" le="5"/><detail><contact callsign="Ranger"/><__group name="Blue" role="Team Member"/></detail></event>')


def test_events_in_and_out():
    assert error_meters(32) == 10.0 and error_meters(None) == 10.0 and error_meters(0) is None and 2000 < error_meters(13) < 3500
    n = {"radio_id": "mt1", "node_id": "!abcd0001", "long_name": "Al <1>", "lat": 47.0, "lon": 8.0, "alt": 400, "precision": 13, "battery": 71.4, "last_heard": time.time() - 120}
    xml = node_event(n, "Base & co", time.time()).decode()
    assert 'uid="meshfu-mt1-abcd0001"' in xml and 'callsign="Al &lt;1&gt;"' in xml and 'battery="71"' in xml and "Base &amp; co; heard 2 min ago; position given to within about 3 km" in xml
    assert node_event(dict(n, lat=None), "x", time.time()) is None and node_event(dict(n, precision=0), "x", time.time()) is None
    assert "corrected by hand" in node_event(dict(n, pin_lat=46.0, pin_lon=7.0), "x", time.time()).decode()
    u = read_unit(UNIT)
    assert (u["callsign"], u["lat"], u["team"]) == ("Ranger", 47.1, "Blue") and u["stale"] > time.time()
    assert read_unit(UNIT.replace(b'uid="ANDROID-1"', b'uid="meshfu-mt1-x"')) is None        # our own markers coming back
    assert read_unit(b'<!DOCTYPE x [<!ENTITY a "b">]>' + UNIT) is None and read_unit(b"<event") is None
    assert read_unit(UNIT.replace(b'type="a-f-G-U-C"', b'type="b-t-f"')) is None
    events, rest = split_events(b"junk" + UNIT + UNIT[:40])
    assert events == [UNIT[UNIT.index(b"<event"):]] and rest == UNIT[:40]


@pytest.fixture
def client(tmp_path):
    app = create_app(Config(data_dir=str(tmp_path), demo=True, token="tok"))
    with TestClient(app) as c:
        c.app = app
        yield c


def test_a_tak_client_gets_the_opted_in_nodes_and_is_seen(client):
    rid = client.post("/api/radios", json={"protocol": "demo", "conn": "x", "options": {"period": 3600}}, headers=H).json()["id"]
    end = time.time() + 10
    while len(client.get("/api/radios/%s/nodes" % rid, headers=H).json()) < 5 and time.time() < end:
        time.sleep(0.05)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    assert client.put("/api/tak", json={"serve": {"port": 80}}, headers=H).status_code == 400
    v = client.put("/api/tak", json={"serve": {"on": True, "port": port}, "callsign": "Hut base"}, headers=H).json()
    assert "Listening" in v["note"]["serve"] and v["radios"] == {}

    def talk():
        c = socket.create_connection(("127.0.0.1", port), timeout=5)
        c.settimeout(2)
        got = b""
        try:
            while got.count(b"</event>") < 6:
                got += c.recv(65536)
        except socket.timeout:
            pass
        return c, got

    c, got = talk()
    assert got.count(b"</event>") == 1 and b'callsign="Hut base"' in got           # nothing but the server itself until a radio is opted in
    c.close()
    client.put("/api/tak", json={"radios": {rid: True}}, headers=H)
    c, got = talk()
    assert got.count(b"</event>") == 6 and b'callsign="Alpha"' in got and b"meshfu-%s-demo0001" % rid.encode() in got
    c.sendall(UNIT)
    end = time.time() + 5
    while not client.get("/api/tak", headers=H).json()["units"] and time.time() < end:
        time.sleep(0.05)
    v = client.get("/api/tak", headers=H).json()
    assert v["units"][0]["callsign"] == "Ranger" and v["clients"][0]["callsign"] == "Ranger"
    c.close()
    client.put("/api/tak", json={"serve": {"on": False}}, headers=H)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)


def test_chat_lines_both_ways():
    from meshfu.services.tak import chat_event, read_chat, to_mesh
    ours = chat_event("meshfu-server-x", "Base", 7, "Alpha: at the hut & back", time.time())
    assert b"Alpha: at the hut &amp; back" in ours and read_chat(ours) is None              # our own lines are never carried back
    theirs = ours.replace(b'messageId="meshfu-7"', b'messageId="abc"').replace(b'senderCallsign="Base"', b'senderCallsign="Ranger"').replace(b"Alpha: at the hut &amp; back", b"moving to CP2")
    assert read_chat(theirs) == ("abc", "Ranger", "moving to CP2")
    assert read_chat(theirs.replace(b'chatroom="All Chat Rooms"', b'chatroom="Private"')) is None
    assert to_mesh("Ranger", "moving  to\nCP2") == "»TAK Ranger: moving to CP2" and len(to_mesh("R", "x" * 500).encode()) <= 200


def test_tls_with_device_certificates(client, tmp_path):
    import io, ssl, zipfile
    from cryptography.hazmat.primitives.serialization import pkcs12, Encoding, PrivateFormat, NoEncryption
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    v = client.put("/api/tak", json={"serve": {"on": True, "port": port, "tls": True}}, headers=H).json()
    assert "TLS" in v["note"]["serve"]
    assert client.get("/api/tak/package?name=../x", headers=H).status_code == 400
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/tak/package?name=Tablet 1", headers=H).content))
    assert sorted(z.namelist()) == ["MANIFEST/manifest.xml", "cert/Tablet_1.p12", "cert/config.pref", "cert/truststore.p12"]
    assert (":%d:ssl" % port).encode() in z.read("cert/config.pref")
    key, cert, _ = pkcs12.load_key_and_certificates(z.read("cert/Tablet_1.p12"), b"atakatak")
    _, _, cas = pkcs12.load_key_and_certificates(z.read("cert/truststore.p12"), b"atakatak")
    (tmp_path / "c.pem").write_bytes(cert.public_bytes(Encoding.PEM) + key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    (tmp_path / "ca.pem").write_bytes(cas[0].public_bytes(Encoding.PEM))
    ctx = ssl.create_default_context(cafile=str(tmp_path / "ca.pem"))
    ctx.load_cert_chain(str(tmp_path / "c.pem"))
    with ctx.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5), server_hostname="127.0.0.1") as c:
        c.settimeout(3)
        assert b"</event>" in c.recv(65536)                                                 # a device with its certificate gets in
    bare = ssl.create_default_context(cafile=str(tmp_path / "ca.pem"))
    with pytest.raises((ssl.SSLError, OSError)):
        with bare.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5), server_hostname="127.0.0.1") as c:
            c.settimeout(3)
            c.sendall(b"x")
            assert c.recv(10) == b"" and (_ for _ in ()).throw(OSError("closed"))            # one without is turned away
    client.put("/api/tak", json={"serve": {"on": False}}, headers=H)


def test_drawings_go_to_tak_as_shapes_and_tak_drawings_come_in(client):
    from meshfu.services.tak import read_shape, shape_event, argb
    assert argb("#ff0000") == -65536 and argb("#ffffff", 0) == 0xFFFFFF
    area = {"geometry": {"type": "Polygon", "coordinates": [[[8.0, 47.0], [8.1, 47.0], [8.1, 47.1], [8.0, 47.0]]]}, "properties": {"name": "High <water>", "color": "#2563eb", "kind_name": "Flood", "who": "a"}}
    xml = shape_event("meshfu-draw-x-1", area, 1000.0)
    assert b'type="u-d-f"' in xml and xml.count(b"<link point=") == 4 and b"High &lt;water&gt;" in xml and read_shape(xml) is None    # our own shapes are not read back
    kind, f = read_shape(xml.replace(b"meshfu-draw-x-1", b"abc-1"))
    assert kind == "add" and f["geometry"]["type"] == "Polygon" and f["properties"]["color"] == "#2563eb" and f["properties"]["name"] == "High <water>"

    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    client.put("/api/tak", json={"serve": {"on": True, "port": port}, "callsign": "Hut"}, headers=H)
    one = client.post("/api/drawings", json={"name": "Camp", "kind": "safe", "geometry": {"type": "Point", "coordinates": [8.2, 47.2]}}, headers=H).json()["features"][0]
    c = socket.create_connection(("127.0.0.1", port), timeout=5)
    c.settimeout(2)

    def until(mark, got=b""):
        try:
            while mark not in got:
                got += c.recv(65536)
        except socket.timeout:
            pass
        return got

    got = until(b"b-m-p-s-m")
    assert b'uid="meshfu-draw-Hut-%d"' % one["id"] in got and b'callsign="Camp"' in got           # a new connection is given what is drawn
    client.post("/api/drawings", json={"name": "Line", "kind": "wildfire", "geometry": {"type": "LineString", "coordinates": [[8.0, 47.0], [8.1, 47.1]]}}, headers=H)
    assert b'callsign="Line"' in until(b'callsign="Line"')                                          # and each new drawing as it is made
    client.delete("/api/drawings/%d" % one["id"], headers=H)
    got = until(b"t-x-d-d")
    assert b"__forcedelete" in got and b'<link uid="meshfu-draw-Hut-%d"' % one["id"] in got

    circle = (b'<event version="2.0" uid="tak-c1" type="u-d-c-c" how="h-e" time="2026-01-01T00:00:00Z" start="2026-01-01T00:00:00Z" stale="2099-01-01T00:00:00Z"><point lat="47.1" lon="8.1" hae="0" ce="5" le="5"/>'
              b'<detail><shape><ellipse major="500" minor="500" angle="360"/></shape><strokeColor value="-65536"/><contact callsign="Keep out"/></detail></event>')
    c.sendall(circle)
    end = time.time() + 5
    while not client.get("/api/tak", headers=H).json()["shapes_in"] and time.time() < end:
        time.sleep(0.05)
    f = client.get("/api/tak", headers=H).json()["shapes_in"][0]
    assert f["properties"]["name"] == "Keep out" and f["properties"]["color"] == "#ff0000" and f["geometry"]["type"] == "Polygon" and len(f["geometry"]["coordinates"][0]) == 49
    c.sendall(b'<event version="2.0" uid="x" type="t-x-d-d" how="m-g" time="2026-01-01T00:00:00Z" start="2026-01-01T00:00:00Z" stale="2099-01-01T00:00:00Z"><point lat="0" lon="0" hae="0" ce="9" le="9"/><detail><link uid="tak-c1" relation="none" type="none"/></detail></event>')
    end = time.time() + 5
    while client.get("/api/tak", headers=H).json()["shapes_in"] and time.time() < end:
        time.sleep(0.05)
    assert client.get("/api/tak", headers=H).json()["shapes_in"] == []
    client.put("/api/tak", json={"shapes": False}, headers=H)
    c2 = socket.create_connection(("127.0.0.1", port), timeout=5)
    c2.settimeout(1.5)
    got = b""
    try:
        while True:
            got += c2.recv(65536)
    except socket.timeout:
        pass
    assert b"meshfu-server-Hut" in got and b"meshfu-draw" not in got
    c.close(); c2.close()
    client.put("/api/tak", json={"serve": {"on": False}}, headers=H)


def test_tak_stress_test_times_what_comes_back(client):
    """Against MeshFu's own TAK gateway, which passes each device's reports to the others as a TAK server does."""
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    assert client.get("/api/takstress", headers=H).status_code == 404                               # off until an administrator turns it on
    client.put("/api/plugins/takstress", json={"enabled": True}, headers=H)
    client.put("/api/tak", json={"serve": {"on": True, "port": port}}, headers=H)
    assert client.post("/api/takstress", json={"host": "127.0.0.1", "port": port, "clients": "many"}, headers=H).status_code == 400
    assert client.post("/api/takstress", json={"host": "127.0.0.1", "port": port, "tls": True, "clients": 2, "per_minute": 60, "seconds": 10}, headers=H).status_code == 400   # no certificate for that server
    v = client.post("/api/takstress", json={"host": "127.0.0.1", "port": port, "clients": 4, "per_minute": 120, "seconds": 1}, headers=H).json()
    assert v["running"]["seconds"] == 10 and v["running"]["state"] == "running"                     # the shortest test is ten seconds
    assert client.post("/api/takstress", json={"host": "127.0.0.1", "port": port, "clients": 1, "per_minute": 1, "seconds": 10}, headers=H).status_code == 400    # one at a time
    end = time.time() + 30
    while time.time() < end and not client.get("/api/takstress", headers=H).json()["last"]:
        time.sleep(0.3)
    r = client.get("/api/takstress", headers=H).json()["last"]
    assert r["state"] == "done" and r["connected"] == 4 and r["failed"] == 0 and r["sent"] >= 40
    assert r["received"] >= r["sent"] * 0.95 and r["latency_ms"]["median"] < 500 and r["verdict"].startswith("The server held this load") and r["timeline"]
    assert not any(k.startswith("_") for k in r)
    assert not [u for u in client.get("/api/tak", headers=H).json()["units"] if "LOADTEST" not in u["uid"]]
    client.put("/api/tak", json={"serve": {"on": False}}, headers=H)
