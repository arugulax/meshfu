"""The Resources plugin: what MeshFu and everything it runs cost this machine, in one place.

  machine     processor cores and how busy they are, memory in use, disk free where the data is
  MeshFu      the server itself and each radio's driver process (memory and processor share)
  servers     every container of the TAK, voice and video servers MeshFu manages, grouped by server

Processes are read from the system every ten seconds, which costs next to nothing. Containers are asked of the
container tool, which takes a second or two, so that is done only while someone has the page open (and for two
minutes after). The last half hour is kept for the small charts.

Processor figures are shares of ONE core, as the container tool gives them: 100 % is one core fully busy, and a
machine with eight cores has 800 % to give.
"""
import asyncio, collections, os, shutil, time

EVERY_S, CONTAINERS_EVERY_S, WATCH_S, KEEP = 10, 30, 120, 180
TICKS = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def _cpu_ticks(pid):
    try:
        with open("/proc/%d/stat" % pid) as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])              # user and system time of the process
    except (OSError, IndexError, ValueError):
        return None


def _rss_mb(pid):
    try:
        for line in open("/proc/%d/status" % pid):
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    return None


def _machine_ticks():
    try:
        f = [int(x) for x in open("/proc/stat").readline().split()[1:8]]
        return sum(f), f[3] + f[4]                  # all, idle (with waiting for disk)
    except (OSError, ValueError, IndexError):
        return None, None


def _memory():
    try:
        rows = dict(line.split(":", 1) for line in open("/proc/meminfo"))
        mb = lambda k: int(rows[k].split()[0]) / 1024
        return round(mb("MemTotal")), round(mb("MemTotal") - mb("MemAvailable"))
    except (OSError, KeyError, ValueError):
        return None, None


def parse_size(text):
    """'305.8MiB' or '2.9GiB' (as the container tool writes memory) -> megabytes."""
    text = (text or "").strip()
    for unit, k in (("GiB", 1024), ("MiB", 1), ("KiB", 1 / 1024), ("GB", 953.67), ("MB", 0.9537), ("kB", 0.00095), ("B", 1 / 1048576)):
        if text.endswith(unit):
            try:
                return round(float(text[:-len(unit)]) * k, 1)
            except ValueError:
                return None
    return None


class Resources:
    def __init__(self, store, host, takadmin, data_dir, on=lambda: True):
        self.store, self.host, self.takadmin, self.data_dir, self.on = store, host, takadmin, data_dir, on
        self._task, self._watched, self._last_ticks, self._last_machine, self._containers_at = None, 0, {}, None, 0
        self.now = {"t": 0, "machine": {}, "meshfu": [], "servers": [], "containers_asked": False, "note": ""}
        self.history = collections.deque(maxlen=KEEP)

    def start(self):
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def close(self):
        if self._task:
            self._task.cancel()

    def view(self):
        self._watched = time.time()
        return dict(self.now, history=list(self.history), every_s=EVERY_S)

    async def _run(self):
        while True:
            try:
                if self.on():
                    await self.sample()
            except Exception:
                pass
            await asyncio.sleep(EVERY_S)

    def _share(self, key, pid, dt):
        ticks = _cpu_ticks(pid)
        before = self._last_ticks.get(key)
        self._last_ticks[key] = (pid, ticks)
        if ticks is None or before is None or before[0] != pid or before[1] is None or dt <= 0:
            return None
        return round(max(0.0, (ticks - before[1]) / TICKS / dt * 100), 1)

    async def sample(self, now=None):
        now = now or time.time()
        dt = now - (self.now["t"] or now)
        rows = [{"id": "server", "name": "MeshFu server", "kind": "server", "memory_mb": _rss_mb(os.getpid()), "cpu": self._share("server", os.getpid(), dt)}]
        for r in self.store.radios():
            p = self.host.get(r["id"])
            pid = p.proc.pid if p is not None and getattr(p, "proc", None) is not None and p.proc.returncode is None else None
            rows.append({"id": r["id"], "name": r.get("label") or r["id"], "kind": r["protocol"], "running": pid is not None,
                         "memory_mb": _rss_mb(pid) if pid else None, "cpu": self._share(r["id"], pid, dt) if pid else None})
        total, idle = _machine_ticks()
        busy = None
        if total is not None and self._last_machine and total > self._last_machine[0]:
            busy = round(100 * (1 - (idle - self._last_machine[1]) / (total - self._last_machine[0])), 1)
        self._last_machine = (total, idle) if total is not None else None
        mem_total, mem_used = _memory()
        try:
            disk = shutil.disk_usage(self.data_dir)
            disk_free, disk_total = round(disk.free / 1024 ** 3, 1), round(disk.total / 1024 ** 3, 1)
        except OSError:
            disk_free = disk_total = None
        try:
            load = round(os.getloadavg()[0], 2)
        except OSError:
            load = None
        machine = {"cores": os.cpu_count() or 1, "busy": busy, "load": load, "memory_total_mb": mem_total, "memory_used_mb": mem_used, "disk_free_gb": disk_free, "disk_total_gb": disk_total}
        servers, asked, note = self.now["servers"], self.now["containers_asked"], self.now["note"]
        if now - self._watched <= WATCH_S and now - self._containers_at >= CONTAINERS_EVERY_S:
            self._containers_at = now
            servers, note = await asyncio.get_running_loop().run_in_executor(None, self._servers)
            asked = True
        elif now - self._watched > WATCH_S:
            asked = False                           # nobody is looking: the container figures shown would be stale
        self.now = {"t": now, "machine": machine, "meshfu": rows, "servers": servers, "containers_asked": asked, "note": note}
        sum_of = lambda items, k: round(sum(x[k] or 0 for x in items), 1)
        boxes = [c for s in servers for c in s["containers"]] if asked else []
        self.history.append({"t": now, "busy": busy, "memory_used_mb": mem_used, "meshfu_mb": sum_of(rows, "memory_mb"), "meshfu_cpu": sum_of(rows, "cpu"),
                             "servers_mb": sum_of(boxes, "memory_mb") if asked else None, "servers_cpu": sum_of(boxes, "cpu") if asked else None})
        return self.now

    def _servers(self):
        """Every managed server with its containers' figures. One call to the container tool for all of them."""
        conf = self.takadmin.conf()
        names = [n for s in conf["servers"] for n in s["containers"]]
        if not names:
            return [], ""
        from .takadmin import TakAdminError, KINDS
        try:
            out = self.takadmin._d("stats", "--no-stream", "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}", timeout=30, check=False)
        except TakAdminError as e:
            return [], str(e)
        seen = {}
        for line in out.splitlines():
            f = line.split("|")
            if len(f) == 3:
                try:
                    cpu = float(f[1].strip().rstrip("%"))
                except ValueError:
                    cpu = None
                seen[f[0]] = (cpu, parse_size(f[2].split("/")[0]))
        servers = []
        for s in conf["servers"]:
            boxes = [{"name": n, "running": n in seen, "cpu": seen[n][0] if n in seen else None, "memory_mb": seen[n][1] if n in seen else None} for n in s["containers"]]
            servers.append({"id": s["id"], "name": s["name"], "kind": s["kind"], "kind_name": KINDS[s["kind"]]["name"], "containers": boxes,
                            "running": sum(1 for b in boxes if b["running"]), "memory_mb": round(sum(b["memory_mb"] or 0 for b in boxes), 1), "cpu": round(sum(b["cpu"] or 0 for b in boxes), 1)})
        return servers, ""
