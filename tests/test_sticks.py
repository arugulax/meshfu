import json, os, sys, time
import pytest
from fastapi.testclient import TestClient
from meshfu.api.app import create_app
from meshfu.config import Config
from meshfu.drivers.base import RadioError
from meshfu.services.sticks import load_profile, scan_usb

H = {"Authorization": "Bearer tok"}


def fake_usb(root, serial="S123", ids=("1a86", "5512")):
    d = root / "1-1"
    d.mkdir(parents=True)
    for name, text in (("idVendor", ids[0]), ("idProduct", ids[1]), ("serial", serial), ("product", "USB radio")):
        (d / name).write_text(text + "\n")


def test_profile_and_scan(tmp_path):
    assert load_profile(str(tmp_path / "none.json")) is None
    bad = tmp_path / "bad.json"; bad.write_text('{"usb_ids": ["1a86:5512"], "protocols": {"demo": {"conn": "x"}}}')
    with pytest.raises(RadioError):
        load_profile(str(bad))
    fake_usb(tmp_path / "usb")
    assert scan_usb(["1a86:5512"], str(tmp_path / "usb")) == [{"serial": "S123", "usb_id": "1a86:5512", "product": "USB radio", "port": "1-1"}]
    assert scan_usb(["ffff:0000"], str(tmp_path / "usb")) == []


def test_a_transceiver_is_switched_between_protocols(tmp_path):
    fake_usb(tmp_path / "usb")
    log = tmp_path / "switch.log"
    prof = {"usb_ids": ["1a86:5512"], "protocols": {
        "demo": {"command": [sys.executable, "-c", "import sys; open(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')" % str(log), "demo", "{serial}"], "conn": "one-{serial}"},
        "meshcore": {"command": [sys.executable, "-c", "import sys; sys.exit('no such firmware')"], "conn": "tcp:127.0.0.1:1"}}}
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "sticks.json").write_text(json.dumps(prof))
    app = create_app(Config(data_dir=str(tmp_path / "data"), demo=True, token="tok", usb_root=str(tmp_path / "usb")))
    with TestClient(app) as c:
        v = c.get("/api/sticks", headers=H).json()
        assert v["enabled"] and v["sticks"][0]["serial"] == "S123" and v["sticks"][0]["protocol"] is None
        assert c.post("/api/sticks/NOPE", json={"protocol": "demo"}, headers=H).status_code == 409
        r = c.post("/api/sticks/S123", json={"protocol": "demo", "label": "Stick"}, headers=H).json()
        assert (r["id"], r["conn"], r["stick"]) == ("dm1", "one-S123", "S123") and log.read_text() == "demo S123\n"
        end = time.time() + 10
        while c.get("/api/radios", headers=H).json()[0]["status"]["state"] != "connected" and time.time() < end:
            time.sleep(0.05)
        bad = c.post("/api/sticks/S123", json={"protocol": "meshcore"}, headers=H)
        assert bad.status_code == 409 and "no such firmware" in bad.json()["detail"]
        assert c.get("/api/radios", headers=H).json()[0]["status"]["state"] == "disconnected"      # it was let go of before the switch
        assert c.post("/api/radios/dm1/connect", headers=H).status_code == 200                      # connecting switches the stick back
        assert log.read_text() == "demo S123\ndemo S123\n" and len(c.get("/api/radios", headers=H).json()) == 1
        assert c.get("/api/sticks", headers=H).json()["sticks"][0]["protocol"] == "demo"
        assert isinstance(c.get("/api/ports", headers=H).json(), list)
        st = c.get("/api/bluetooth/status", headers=H)
        assert st.status_code == 200 and "pairing" in st.json()
