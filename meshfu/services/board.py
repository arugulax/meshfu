"""The Bulletin board plugin: notices that stay, for people on the page and for nodes on the mesh.

Boards are named lists of short posts (general, weather, roads...). People signed in to MeshFu read and post on the
page. A node on the mesh does the same with direct messages to a radio that an administrator opted in:

    BB                      what this is, and the commands
    BB LIST                 the boards, with how many posts each holds
    BB READ board           the newest posts on a board (three, newest first)
    BB POST board words     put a post on a board

Nothing is sent on a radio that is not opted in. Answers go out as automatic messages: through the radio's airtime
gate, at most three for one command, and one command per node every ten seconds. Posts expire after a set number
of days.
"""
import asyncio, re, time

DEFAULTS = {"radios": {}, "keep_days": 30, "boards": ["general"]}
BOARD = re.compile(r"^[a-z0-9][a-z0-9-]{0,19}$")
MAX_TEXT, GAP_S, READ_N = 180, 10, 3


class BoardError(Exception):
    pass


class Board:
    def __init__(self, store, radios, on=lambda: True):
        self.store, self.radios, self.on = store, radios, on
        self._last = {}                             # (radio, node) -> when it last gave a command
        self._loop = None
        radios.hub.listeners.append(self._on_event)

    def start(self):
        self._loop = asyncio.get_running_loop()

    # ---- settings
    def conf(self):
        c = dict(DEFAULTS, **(self.store.pref("board") or {}))
        return c

    def set_conf(self, body):
        c = self.conf()
        if isinstance(body.get("radios"), dict):
            c["radios"] = {str(k): True for k, v in body["radios"].items() if v}
        if "keep_days" in body:
            try:
                c["keep_days"] = max(1, min(365, int(body["keep_days"])))
            except (TypeError, ValueError):
                raise BoardError("Days to keep a post: a number from 1 to 365.")
        if isinstance(body.get("boards"), list):
            names = []
            for b in body["boards"]:
                names.append(self._board(b))
            c["boards"] = sorted(set(names)) or ["general"]
        self.store.set_pref("board", c)
        return c

    @staticmethod
    def _board(name):
        name = str(name or "").strip().lower().replace(" ", "-")
        if not BOARD.match(name):
            raise BoardError("A board name is up to 20 letters, digits and dashes.")
        return name

    # ---- posts
    def _clean(self):
        self.store._run("DELETE FROM bulletins WHERE t<?", (time.time() - self.conf()["keep_days"] * 86400,))

    def boards(self):
        self._clean()
        counts = {r["board"]: r for r in self.store._all("SELECT board, COUNT(*) AS n, MAX(t) AS t FROM bulletins GROUP BY board")}
        names = sorted(set(self.conf()["boards"]) | set(counts))
        return [{"board": b, "posts": (counts.get(b) or {"n": 0})["n"], "newest": (counts.get(b) or {"t": None})["t"]} for b in names]

    def posts(self, board, limit=100):
        return [dict(r) for r in self.store._all("SELECT * FROM bulletins WHERE board=? ORDER BY t DESC LIMIT ?", (self._board(board), max(1, min(500, int(limit)))))]

    def post(self, board, text, who, via="page", radio_id=None, node_id=None):
        board, text = self._board(board), " ".join(str(text or "").split())[:MAX_TEXT]
        if not text:
            raise BoardError("Write something to post.")
        if via != "page" and board not in self.conf()["boards"]:
            raise BoardError("There is no board named %s." % board)       # only people on the page start new boards
        now = time.time()
        self.store._run("INSERT INTO bulletins (board, text, who, via, radio_id, node_id, t) VALUES (?,?,?,?,?,?,?)", (board, text, str(who)[:60], via, radio_id, node_id, now))
        self.radios.hub.publish(None, "board", {"board": board})
        return self.posts(board, 1)[0]

    def remove(self, post_id):
        self.store._run("DELETE FROM bulletins WHERE id=?", (int(post_id),))
        self.radios.hub.publish(None, "board", None)

    # ---- the mesh side
    def answer(self, radio_id, node_id, name, text):
        """What to say back to one command: a list of at most three short messages, or None when it is not a command."""
        words = str(text or "").strip().split()
        if not words or words[0].upper() != "BB":
            return None
        cmd = words[1].upper() if len(words) > 1 else "HELP"
        try:
            if cmd == "LIST":
                rows = self.boards()
                return ["Boards: " + ", ".join("%s (%d)" % (b["board"], b["posts"]) for b in rows)[:190]]
            if cmd == "READ":
                if len(words) < 3:
                    return ["BB READ board. Boards: " + ", ".join(b["board"] for b in self.boards())[:160]]
                got = self.posts(words[2], READ_N)
                if not got:
                    return ["Nothing on %s yet." % self._board(words[2])]
                return [("%s %s: %s" % (time.strftime("%m-%d %H:%M", time.gmtime(p["t"])), p["who"][:16], p["text"]))[:200] for p in got]
            if cmd == "POST":
                if len(words) < 4:
                    return ["BB POST board your words"]
                self.post(words[2], " ".join(words[3:]), name, via="mesh", radio_id=radio_id, node_id=node_id)
                return ["Posted to %s." % self._board(words[2])]
        except BoardError as e:
            return [str(e)[:190]]
        return ["Bulletin board. BB LIST | BB READ board | BB POST board words"]

    def _on_event(self, radio_id, kind, data):
        if kind != "message" or not data or data.get("direction") != "rx" or data.get("peer") is None or not self.on():
            return
        if not self.conf()["radios"].get(radio_id) or not str(data.get("text") or "").strip().upper().startswith("BB"):
            return
        node, now = data.get("from_id") or data.get("peer"), time.time()
        if now - self._last.get((radio_id, node), 0) < GAP_S:
            return
        self._last[(radio_id, node)] = now
        if len(self._last) > 5000:
            self._last.clear()
        out = self.answer(radio_id, node, data.get("from_name") or node, data.get("text"))
        if out and self._loop:
            asyncio.run_coroutine_threadsafe(self._say(radio_id, data.get("peer"), out[:READ_N]), self._loop)

    async def _say(self, radio_id, peer, lines):
        for i, line in enumerate(lines):
            try:
                await self.radios.send_text(radio_id, line, peer=peer, automatic=True)
            except Exception:
                return                              # dark, over the limit or not connected: say no more
            if i + 1 < len(lines):
                await asyncio.sleep(4)
