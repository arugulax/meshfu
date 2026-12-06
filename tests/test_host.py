import asyncio
import pytest
from meshfu.drivers.base import RadioError
from meshfu.drivers.host import DriverHost


def run(coro):
    return asyncio.run(coro)


async def until(cond, seconds=10):
    for _ in range(int(seconds * 20)):
        if cond():
            return True
        await asyncio.sleep(0.05)
    return False


def test_demo_driver_runs_in_its_own_process_and_sends():
    async def go():
        packets, events = [], []
        host = DriverHost(lambda rid, p: packets.append(p), lambda rid, k, d: events.append((k, d)))
        r = host.add("dm1", "demo", "x", {"period": 0.05})
        r.start()
        assert await until(lambda: r.status["state"] == "connected" and len(packets) > 12)
        assert r.about["capabilities"] and r.status["me"]["id"] == "!demo0000"
        assert isinstance(packets[0]["raw"], bytes)
        sent = await r.call("send_text", text="hi", peer="!demo0001")
        assert await until(lambda: any(f.get("fact") == "ack" and f["packet_id"] == sent["packet_id"] for p in packets for f in p.get("facts", [])))
        with pytest.raises(RadioError):
            await r.call("send_text", text="x" * 500)
        with pytest.raises(RadioError):
            await r.call("os_system")
        pid = r.proc.pid
        await host.close()
        assert r.proc.returncode is not None and r.status["state"] == "disconnected" and pid
    run(go())


def test_a_leaking_driver_is_killed_and_started_again():
    async def go():
        host = DriverHost(lambda *a: None, lambda *a: None, limits={"threads": 12}, watch_every=0.1, backoff_scale=0.01)
        r = host.add("dm1", "demo", "x", {"period": 0.01, "leak": True})
        r.start()
        assert await until(lambda: r.restarts >= 2, 20)
        assert await until(lambda: "threads" in r.status["error"] or r.status["state"] in ("connecting", "connected"))
        await host.close()
    run(go())


def test_an_unknown_protocol_is_an_error_not_a_crash():
    async def go():
        host = DriverHost(lambda *a: None, lambda *a: None, backoff_scale=0.01)
        r = host.add("zz1", "nonsense", "x")
        r.start()
        assert await until(lambda: "No driver" in r.status["error"])
        with pytest.raises(RadioError):
            await r.call("send_text", text="hi")
        await host.close()
    run(go())
