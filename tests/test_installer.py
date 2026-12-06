import time

import pytest
from fastapi.testclient import TestClient
from meshfu.api.app import create_app
from meshfu.config import Config
from meshfu.services.installer import port_free

H = {"Authorization": "Bearer tok"}


class FakeDocker:
    """Stands in for the container tool: remembers what it was asked and opens the server's port when "run" is called."""
    def __init__(self):
        self.calls, self.exists, self.sock = [], False, None

    def __call__(self, *args, timeout=60, binary=False, check=True, feed=None):
        import socket
        self.calls.append(args)
        if args[0] == "version":
            return "27.0\n"
        if args[0] == "ps":
            return "running\n" if self.exists else ""
        if args[0] == "run" and "--rm" in args:
            return ""                                          # a helper run (handing a folder to the image's user)
        if args[0] == "run":
            self.exists = True
            port = int(next(a for a in args if a.endswith(":8087")).split(":")[0])
            self.sock = socket.socket(); self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); self.sock.bind(("127.0.0.1", port)); self.sock.listen(1)
            return "abc\n"
        if args[0] == "inspect":
            return "running\n"
        if args[0] == "rm":
            self.exists = False
            if self.sock:
                self.sock.close()
        return ""


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Config(data_dir=str(tmp_path), demo=True, token="tok"))) as c:
        c.docker = FakeDocker()
        c.app.state.takadmin._d = c.docker
        yield c


def facts(**over):
    return lambda: dict({"cores": 8, "memory_gb": 16.0, "memory_free_gb": 12.0, "disk_free_gb": 100.0, "machine": "x86_64", "tool": "docker", "tool_version": "27.0", "tool_error": "", "data_inside": True}, **over)


def test_suggestion_follows_the_machine(client):
    ins = client.app.state.installer
    ins._facts = facts()
    v = client.get("/api/installer", headers=H).json()
    assert v["suggested"] == "official" and all(c["fit"] == "fits" for c in v["choices"] if c.get("needs"))
    ins._facts = facts(cores=4, memory_gb=4.0, memory_free_gb=3.2, disk_free_gb=20.0)
    v = client.get("/api/installer", headers=H).json()
    fit = {c["id"]: c["fit"] for c in v["choices"]}
    assert v["suggested"] == "opentakserver" and fit["official"] == "too small" and fit["opentakserver"] == "tight" and fit["freetakserver"] == "fits"
    ins._facts = facts(cores=4, memory_gb=1.0, memory_free_gb=0.6, disk_free_gb=2.0, machine="aarch64")
    v = client.get("/api/installer", headers=H).json()
    assert v["suggested"] is None and "free memory" in " ".join(next(c for c in v["choices"] if c["id"] == "freetakserver")["why"])
    ins._facts = facts(machine="aarch64")
    assert client.get("/api/installer", headers=H).json()["suggested"] == "freetakserver"       # the heavier two are published for PC processors
    assert client.get("/api/installer").status_code == 401


def test_offered_once(client):
    assert client.get("/api/me", headers=H).json()["tak_offer"] is True
    client.post("/api/installer/offered", headers=H)
    assert client.get("/api/me", headers=H).json()["tak_offer"] is False


def test_choosing_an_existing_server_opens_its_screen(client):
    assert client.post("/api/installer/choose", json={"id": "existing"}, headers=H).json() == {"plugin": "takserver"}
    assert next(p for p in client.get("/api/plugins", headers=H).json() if p["id"] == "takserver")["enabled"]
    assert client.post("/api/installer/choose", json={"id": "nope"}, headers=H).status_code == 400


def test_freetakserver_install_and_removal(client):
    ports = {"cot": 0, "cot_tls": 0, "packages": 0, "packages_tls": 0, "api": 0}
    import socket
    for k in ports:                                            # five ports nothing is using
        s = socket.socket(); s.bind(("127.0.0.1", 0)); ports[k] = s.getsockname()[1]; s.close()
    assert client.post("/api/installer/freetakserver", json={"host": "", "ports": ports}, headers=H).status_code == 400
    assert client.post("/api/installer/freetakserver", json={"host": "tak.example.org", "ports": dict(ports, api=ports["cot"])}, headers=H).status_code == 400
    busy = socket.socket(); busy.bind(("0.0.0.0", 0)); busy.listen(1)
    r = client.post("/api/installer/freetakserver", json={"host": "tak.example.org", "ports": dict(ports, packages=busy.getsockname()[1])}, headers=H)
    assert r.status_code == 400 and "in use" in r.json()["detail"]
    busy.close()
    client.post("/api/dark", json={"on": True}, headers=H)
    assert client.post("/api/installer/freetakserver", json={"host": "tak.example.org", "ports": ports}, headers=H).status_code == 400      # dark: nothing is downloaded
    client.post("/api/dark", json={"on": False}, headers=H)
    assert client.post("/api/installer/freetakserver", json={"host": "tak.example.org", "ports": ports}, headers=H).json()["state"] == "working"
    for _ in range(100):
        job = client.get("/api/installer", headers=H).json()["job"]
        if job["state"] != "working":
            break
        time.sleep(0.2)
    assert job["state"] == "done", job
    run = next(c for c in client.docker.calls if c[0] == "run" and "-d" in c)
    store = str(client.app.state.store_dir) + "/tak/freetakserver"
    assert "FTS_USER_ADDRESS=tak.example.org" in run and "127.0.0.1:%d:19023" % ports["api"] in run and store + ":/opt/fts" in run and run[-1].startswith("ghcr.io/freetakteam/freetakserver")
    assert __import__("os").path.isdir(store)                                           # its data lives inside MeshFu's data folder
    assert [c[0] for c in client.docker.calls if c[0] in ("pull", "run")] == ["pull", "run", "run"]          # fetched, folder handed over, started
    server = client.app.state.takadmin.conf()["servers"][0]
    assert server["kind"] == "freetakserver" and server["api"] == "http://127.0.0.1:%d" % ports["api"] and server["host"] == "tak.example.org"
    assert next(p for p in client.get("/api/plugins", headers=H).json() if p["id"] == "ftsadmin")["enabled"]
    assert client.get("/api/me", headers=H).json()["tak_offer"] is False
    v = client.get("/api/installer", headers=H).json()
    assert next(c for c in v["choices"] if c["id"] == "freetakserver")["installed"] == "meshfu-fts"
    assert client.post("/api/installer/freetakserver", json={"host": "tak.example.org", "ports": ports}, headers=H).status_code == 400      # its ports are now taken
    assert client.delete("/api/installer/freetakserver?data=true", headers=H).json() == {"ok": True}
    assert any(c[0] == "run" and "rm -rf /t/freetakserver" in c for c in client.docker.calls) and client.app.state.takadmin.conf()["servers"] == []
    assert port_free(ports["cot"], "127.0.0.1")


def test_opentakserver_refusals(client):
    ins = client.app.state.installer
    body = {"host": "tak.example.org", "ports": {"web": 47443, "api": 47080, "api_tls": 47444, "enroll": 47456, "cot": 47088, "cot_tls": 47089, "mqtt": 47883, "local": 47081}}
    assert client.post("/api/installer/opentakserver", json=dict(body, host=""), headers=H).status_code == 400
    assert client.post("/api/installer/opentakserver", json=dict(body, ports=dict(body["ports"], web=47080)), headers=H).status_code == 400
    assert client.post("/api/installer/opentakserver", json=dict(body, again=True), headers=H).status_code == 400            # nothing to bring back
    client.post("/api/dark", json={"on": True}, headers=H)
    assert client.post("/api/installer/opentakserver", json=body, headers=H).status_code == 400
    client.post("/api/dark", json={"on": False}, headers=H)
    kept = type(ins).data_host
    type(ins).data_host = property(lambda self: "")           # as when MeshFu cannot tell where its data folder is on the machine
    try:
        assert "data folder" in client.post("/api/installer/opentakserver", json=body, headers=H).json()["detail"]
    finally:
        type(ins).data_host = kept
    v = client.get("/api/installer", headers=H).json()
    assert v["ots_missing"] is False and set(v["ots_ports"]) == set(body["ports"])


def test_opentakserver_files_are_well_formed():
    from meshfu.services.installer import OTS, OTS_OVERRIDE, OTS_DOCKERFILE
    text = OTS_OVERRIDE % dict(OTS["ports"], version=OTS["version"])
    names = [line.split(":", 1)[1].strip() for line in text.splitlines() if "container_name:" in line]
    assert set(OTS["containers"]) <= set(names) and all(n.startswith("meshfu-ots") for n in names)       # never the names of a server installed by hand
    assert '"127.0.0.1:8081:8081"' in text and "opentakserver==${OTS_VERSION}" in OTS_DOCKERFILE and OTS["version"] in OTS_DOCKERFILE % {"version": OTS["version"]}


EXAMPLE = """<Configuration><network><connector port="8446" clientAuth="false" _name="cert_https"/></network>
<auth>
</auth>
<repository><connection url="jdbc:postgresql://tak-database:5432/cot" username="martiuser" password="" /></repository>
<security><tls keystoreFile="/opt/tak/certs/files/takserver.jks" keystorePass="atakatak" truststoreFile="/opt/tak/certs/files/truststore-root.jks" truststorePass="atakatak"></tls></security>
<!--

<certificateSigning CA="{TAKServer | MicrosoftCA}">
    <TAKServerCAConfig keystorePass="atakatak"/>
</certificateSigning>

-->
</Configuration>"""


def test_official_settings_are_made_this_installs_own():
    import xml.dom.minidom
    from meshfu.services.installer import official_config, InstallerError
    out = official_config(EXAMPLE, "dbsecret", "certsecret")
    xml.dom.minidom.parseString(out)
    live = out.split("<!--")[0]
    assert 'password="dbsecret"' in out and "atakatak" not in out and "truststore-intermediate.jks" in out
    assert '<certificateSigning CA="TAKServer">' in live and 'keystorePass="certsecret"' in live and "x509useGroupCache" in out
    for broken in (EXAMPLE.replace("martiuser", "someone"), EXAMPLE.replace("<auth>", "<auth x=\"1\">"), EXAMPLE.replace("{TAKServer", "{Other")):
        with pytest.raises(InstallerError):
            official_config(broken, "a", "b")                    # a layout MeshFu does not know is left alone, not half-changed


def test_official_release_file_is_checked(client, tmp_path):
    import io, zipfile
    def release(name, files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for f in files:
                z.writestr(f, "x")
        return buf.getvalue()
    top = "takserver-docker-5.7-RELEASE-14/"
    good = release(top, [top + "docker/Dockerfile.takserver", top + "docker/Dockerfile.takserver-db", top + "tak/CoreConfig.example.xml"])
    put = lambda name, data: client.put("/api/installer/official/file?name=" + name, content=data, headers=H)
    assert put("takserver-5.7-RELEASE-14_all.deb", b"x").status_code == 400                       # not the Docker release
    assert put("takserver-docker-5.7-RELEASE-14.zip", b"not a zip").status_code == 400
    assert put("takserver-docker-5.7-RELEASE-14.zip", release(top, [top + "readme.txt"])).status_code == 400
    assert put("../../takserver-docker-5.7-RELEASE-14.zip", good).json()["name"] == "takserver-docker-5.7-RELEASE-14.zip"       # kept under its own name, in MeshFu's folder
    v = client.get("/api/installer", headers=H).json()
    assert v["official_file"]["name"] == "takserver-docker-5.7-RELEASE-14.zip" and v["official_site"].startswith("https://tak.gov/")
    assert (tmp_path / "tak" / "official" / "takserver-docker-5.7-RELEASE-14.zip").is_file()
    assert client.post("/api/installer/official", json={"host": "", "ports": {}}, headers=H).status_code == 400
    assert client.put("/api/installer/official/file?name=x.zip", content=good).status_code == 401
