import asyncio, os, socket, subprocess, sys
import pytest

pytest.importorskip("LXMF")
from meshfu.drivers.base import RadioError
from meshfu.drivers.host import DriverHost
from meshfu.drivers.reticulum_driver import parse_conn


def test_conn():
    assert parse_conn("rns:10.0.0.1:4242") == ("10.0.0.1", 4242)
    with pytest.raises(RadioError):
        parse_conn("tcp:host:1")


def test_messages_with_a_loopback_peer(tmp_path):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    peer = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(__file__), "helpers", "reticulum_peer.py"), str(tmp_path / "peer"), str(port)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        address = peer.stdout.readline().strip()
        pages = peer.stdout.readline().strip()
        assert len(address) == 32 and len(pages) == 32

        async def go():
            packets = []
            host = DriverHost(lambda rid, p: packets.append(p), lambda *a: None, limits={"threads": 200})
            r = host.add("rn1", "reticulum", "rns:127.0.0.1:%d" % port, {"dir": str(tmp_path / "me"), "name": "Tester"})
            r.start()
            facts = lambda kind: [f for p in packets for f in p.get("facts", []) if f.get("fact") == kind]
            for _ in range(400):
                if r.status["state"] == "connected" and any(f.get("long_name") == "Echo peer" for f in facts("node")):
                    break
                await asyncio.sleep(0.1)
            assert r.status["state"] == "connected", r.status
            assert len(r.status["me"]["id"]) == 32 and any(f.get("long_name") == "Echo peer" for f in facts("node"))
            with pytest.raises(RadioError):
                await r.call("send_text", text="to nobody", channel=0)
            await r.call("send_text", text="hello", peer=address)
            for _ in range(900):                 # the answer needs a link back to us to be set up first; that can take most of a minute
                if facts("message") and facts("ack"):
                    break
                await asyncio.sleep(0.1)
            assert [f["text"] for f in facts("message")] == ["echo: hello"] and facts("message")[0]["from_name"] == "Echo peer"
            assert facts("ack")[0]["ack"] == "delivered"
            assert oct(os.stat(str(tmp_path / "me" / "identity")).st_mode)[-3:] == "600"
            # ---- a file there and back
            import base64
            events = []
            host.on_event = lambda rid, kind, data: events.append((kind, data))
            with pytest.raises(RadioError):
                await r.call("send_file", peer=address, name="x", data_b64="")
            sent = await r.call("send_file", peer=address, name="../../etc/notes one.txt", data_b64=base64.b64encode(b"hello file").decode(), text="see this")
            assert "notes one.txt" in sent["text"] and "/" not in sent["text"].split("\n")[-1].split(" (")[0]
            for _ in range(600):
                if await r.call("files"):
                    break
                await asyncio.sleep(0.1)
            got = await r.call("files")
            assert [f["name"] for f in got] == ["notes one.txt"] and got[0]["size"] == 10
            assert base64.b64decode((await r.call("file", file_id=got[0]["id"]))["data_b64"]) == b"hello file"
            assert any("notes one.txt" in f["text"] and f["text"].startswith("echo: see this") for f in facts("message"))
            with pytest.raises(RadioError):
                await r.call("file", file_id="../identity")
            # ---- pages
            for _ in range(300):
                if await r.call("page_nodes"):
                    break
                await asyncio.sleep(0.1)
            nodes = await r.call("page_nodes")
            assert nodes and nodes[0]["id"] == pages and nodes[0]["name"] == "Test pages"
            with pytest.raises(RadioError):
                await r.call("page_ask", node=pages, path="/page/../secret")
            page_events = lambda: [d for k, d in events if k == "page"]
            await r.call("page_ask", node=pages)
            await r.call("page_ask", node=pages, path="/page/more.mu")
            await r.call("page_ask", node=pages, path="/file/notes.txt")
            await r.call("page_ask", node=pages, path="/page/none.mu")
            for _ in range(900):
                if len(page_events()) >= 4:
                    break
                await asyncio.sleep(0.1)
            by = {d["path"]: d for d in page_events()}
            assert by["/page/index.mu"]["text"].startswith(">Welcome") and by["/page/more.mu"]["text"] == "More text.\n"
            assert by["/file/notes.txt"]["file"]["name"] == "notes.txt" and not by["/page/none.mu"]["ok"]
            assert sorted(f["name"] for f in await r.call("files")) == ["notes one.txt", "notes.txt"]
            await r.call("forget_file", file_id=by["/file/notes.txt"]["file"]["id"])
            # ---- the node that holds messages: none chosen, so nothing to ask
            assert (await r.call("propagation"))["node"] is None
            with pytest.raises(RadioError):
                await r.call("sync")
            assert (await r.call("set_propagation", node="ab" * 16))["node"] == "ab" * 16
            assert (await r.call("set_propagation"))["node"] is None
            await host.close()

        asyncio.run(go())
    finally:
        peer.kill()
