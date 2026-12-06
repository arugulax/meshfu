"""Reticulum with LXMF messages: this server as one more peer on a Reticulum network, reached through a Reticulum
node elsewhere (rnsd, a radio head, another program) over the network.

Written rns:HOST:PORT (the TCP interface of that node). Options: {"name": the name shown to others, "dir": where
this radio's own identity and Reticulum files are kept (set by the server, inside its data folder)}.
What is heard: announces of LXMF peers (they become nodes, with the name they give) and messages sent to this
identity. Reticulum has no channels and no positions of its own here: every conversation is a direct one.
A first version: messages and announces only, tried against a loopback peer, not yet on a real network."""
import base64, os, re, threading, time

from .base import Driver, RadioError

CONFIG = """[reticulum]
  enable_transport = False
  share_instance = No
  panic_on_interface_error = No

[logging]
  loglevel = 2

[interfaces]
  [[Server link]]
    type = TCPClientInterface
    enabled = yes
    target_host = %s
    target_port = %d
"""


def parse_conn(conn):
    conn = (conn or "").strip()
    if conn.startswith("rns:"):
        host, _, port = conn[4:].rpartition(":")
        if host and port.isdigit():
            return host, int(port)
    raise RadioError("Enter a Reticulum node as rns:HOST:PORT.")


def _safe(name):
    """A file name that is only a name: no folders, nothing odd."""
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", os.path.basename(str(name or "").replace("\\", "/")))[:80].strip(" .")
    return name or "file"


def _size(n):
    return "%d bytes" % n if n < 1024 else "%.0f KB" % (n / 1024) if n < 1024 * 1024 else "%.1f MB" % (n / 1024 / 1024)


class _Heard:
    """One more kind of announce to listen for."""
    def __init__(self, aspect, fn):
        self.aspect_filter, self.fn = aspect, fn

    def received_announce(self, destination_hash, announced_identity, app_data):
        try:
            self.fn(destination_hash, app_data)
        except Exception:
            pass


class ReticulumDriver(Driver):
    protocol, title, mark = "reticulum", "Reticulum (LoRa only for now)", "RN"
    capabilities = ("direct", "acks", "advert", "files", "pages", "propagation")
    max_text = 2000
    actions = (("announce", "Announce this address"),)
    extras = ("files", "file", "forget_file", "send_file", "page_nodes", "page_ask", "propagation", "set_propagation", "sync")
    MAX_FILE = 512 * 1024                        # one file sent or kept, in bytes (it must fit one line of the pipe to the server)

    def start(self):
        self.host, self.port = parse_conn(self.conn)
        self.dir = self.options.get("dir")
        if not self.dir:
            raise RadioError("No folder was specified for this Reticulum identity.")
        self.set_state("connecting")
        try:                                      # Reticulum must be set up on the process's main thread, which is this one
            import LXMF, RNS
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            with open(os.path.join(self.dir, "config"), "w") as f:
                f.write(CONFIG % (self.host, self.port))
            self.RNS, self.LXMF = RNS, LXMF
            self.rns = RNS.Reticulum(configdir=self.dir, loglevel=2)
            idfile = os.path.join(self.dir, "identity")
            if os.path.isfile(idfile):
                self.identity = RNS.Identity.from_file(idfile)
            else:
                self.identity = RNS.Identity()
                self.identity.to_file(idfile)
                os.chmod(idfile, 0o600)
            self.router = LXMF.LXMRouter(identity=self.identity, storagepath=os.path.join(self.dir, "lxmf"))
            name = str(self.options.get("name") or "MeshFu")[:40]
            self.dest = self.router.register_delivery_identity(self.identity, display_name=name)
            self.router.register_delivery_callback(self._on_message)
            RNS.Transport.register_announce_handler(self)
            self.me = {"id": RNS.hexrep(self.dest.hash, delimit=False), "name": name}
            self.names = {}
            # two more kinds of announce are listened for: nodes that serve pages, and nodes that hold messages for later
            self.page_hosts, self.stores, self.links, self.asked = {}, {}, {}, 0
            RNS.Transport.register_announce_handler(_Heard("nomadnetwork.node", self._heard_pages))
            RNS.Transport.register_announce_handler(_Heard("lxmf.propagation", self._heard_store))
            self.files_dir = os.path.join(self.dir, "files")
            os.makedirs(self.files_dir, mode=0o700, exist_ok=True)
            self.pn_file = os.path.join(self.dir, "propagation")
            if os.path.isfile(self.pn_file):
                try:
                    self.router.set_outbound_propagation_node(bytes.fromhex(open(self.pn_file).read().strip()))
                except Exception:
                    pass
        except Exception as e:
            raise RadioError(str(e)[:200] or e.__class__.__name__)
        threading.Thread(target=self._open, daemon=True).start()

    def _open(self):
        try:
            RNS = self.RNS
            for _ in range(40):                   # the link to the node comes up in the background
                if any(getattr(i, "online", False) for i in RNS.Transport.interfaces if "Server link" in str(i)):
                    break
                time.sleep(0.25)
            else:
                raise RadioError("The Reticulum node at %s port %d did not respond." % (self.host, self.port))
            self.set_state("connected")
            self.router.announce(self.dest.hash)
            time.sleep(8)                         # the first announce can go out before the far node is ready to pass it on;
            self.router.announce(self.dest.hash)  # without it reaching them, peers cannot answer us
        except Exception as e:
            self.set_state("error", str(e)[:200] or e.__class__.__name__)
            time.sleep(0.2)
            os._exit(3)

    def stop(self):
        self.set_state("disconnected")

    # RNS calls this for every announce of an LXMF delivery address
    aspect_filter = "lxmf.delivery"

    def received_announce(self, destination_hash, announced_identity, app_data):
        try:
            nid = self.RNS.hexrep(destination_hash, delimit=False)
            if nid == self.me.get("id"):
                return
            name = self.LXMF.display_name_from_app_data(app_data) if app_data else None
            self.names[nid] = name or self.names.get(nid)
            hops = self.RNS.Transport.hops_to(destination_hash)
            self.emit("packet", {"t": time.time(), "dir": "rx", "src": nid, "dst": "^all", "kind": "advert", "hops": hops if hops < 128 else None,
                                 "facts": [{"fact": "node", "node_id": nid, "long_name": name, "role": "LXMF peer", "hops": hops if hops < 128 else None}]})
        except Exception as e:
            self.emit("log", {"level": "warning", "text": "announce not read: %s" % e})

    def _on_message(self, msg):
        try:
            nid = self.RNS.hexrep(msg.source_hash, delimit=False)
            text = msg.content.decode("utf-8", "replace") if isinstance(msg.content, bytes) else str(msg.content or "")
            title = msg.title.decode("utf-8", "replace") if isinstance(msg.title, bytes) else str(msg.title or "")
            got = self._keep_files(msg)
            if got:
                text = (text + "\n" if text else "") + "\n".join("\U0001f4ce %s (%s)" % (f["name"], _size(f["size"])) for f in got)
                self.emit("files", {"peer": nid, "files": got})
            self.emit("packet", {"t": time.time(), "dir": "rx", "src": nid, "dst": self.me["id"], "kind": "text", "packet_id": self.RNS.hexrep(msg.hash, delimit=False),
                                 "facts": [{"fact": "node", "node_id": nid}, {"fact": "message", "direction": "rx", "peer": nid, "from_id": nid, "from_name": self.names.get(nid),
                                                                              "text": (title + ": " if title else "") + text}]})
        except Exception as e:
            self.emit("log", {"level": "warning", "text": "message not read: %s" % e})

    def _send(self, peer, text, fields=None):
        if self.state != "connected":
            raise RadioError("The Reticulum node is not connected.")
        if not peer:
            raise RadioError("Reticulum channels are not supported here. Send to a single peer.")
        RNS, LXMF = self.RNS, self.LXMF
        try:
            dest_hash = bytes.fromhex(peer)
        except ValueError:
            raise RadioError("Invalid Reticulum address.")
        ident = RNS.Identity.recall(dest_hash)
        if ident is None:
            RNS.Transport.request_path(dest_hash)
            raise RadioError("That peer's key is not known yet. It has been requested. Try again after the peer has announced itself.")
        dest = RNS.Destination(ident, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")
        msg = LXMF.LXMessage(dest, self.dest, text, "", fields=fields, desired_method=LXMF.LXMessage.DIRECT)
        # with a node chosen to hold messages, one that cannot be handed over directly is left there for the peer to collect
        held = self.router.get_outbound_propagation_node() is not None
        msg.try_propagation_on_fail = held
        pid = [None]

        def done(m, ack):
            if ack == "delivered" and getattr(m, "method", None) == LXMF.LXMessage.PROPAGATED:
                ack = "stored on the propagation node"
            self.emit("packet", {"t": time.time(), "dir": "rx", "kind": "ack", "facts": [{"fact": "ack", "packet_id": pid[0], "ack": ack}]})

        msg.register_delivery_callback(lambda m: done(m, "delivered"))
        msg.register_failed_callback(lambda m: done(m, "failed: not delivered"))
        self.router.handle_outbound(msg)
        pid[0] = RNS.hexrep(msg.hash, delimit=False) if msg.hash else "rn%d" % int(time.time() * 1000)
        return {"packet_id": pid[0], "from_id": self.me["id"], "from_name": self.me["name"]}

    def send_text(self, text, channel=0, peer=None, reply_to=None, emoji=False):
        if not text or len(text.encode()) > self.max_text:
            raise RadioError("A message must be 1 to %d bytes." % self.max_text)
        return self._send(peer, text)

    # ---- files: sent and received as attachments of a message
    def send_file(self, peer, name, data_b64, text=""):
        try:
            data = base64.b64decode(data_b64 or "", validate=True)
        except ValueError:
            raise RadioError("The file was not received completely.")
        name = _safe(name)
        if not data:
            raise RadioError("The file is empty.")
        if len(data) > self.MAX_FILE:
            raise RadioError("A file can be up to %s." % _size(self.MAX_FILE))
        sent = self._send(peer, str(text or "")[:self.max_text], {self.LXMF.FIELD_FILE_ATTACHMENTS: [[name, data]]})
        return dict(sent, text=((text + "\n") if text else "") + "\U0001f4ce %s (%s)" % (name, _size(len(data))))

    def _keep_files(self, msg):
        fields = msg.fields if isinstance(getattr(msg, "fields", None), dict) else {}
        found = [(n, d) for n, d in (fields.get(self.LXMF.FIELD_FILE_ATTACHMENTS) or []) if isinstance(d, (bytes, bytearray))]
        image = fields.get(self.LXMF.FIELD_IMAGE)
        if isinstance(image, (list, tuple)) and len(image) == 2 and isinstance(image[1], (bytes, bytearray)):
            found.append(("picture." + _safe(str(image[0]))[:8], image[1]))
        out, stem = [], self.RNS.hexrep(msg.hash, delimit=False)[:16]
        for i, (name, data) in enumerate(found[:8]):
            if len(data) > self.MAX_FILE:
                continue
            name = _safe(name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name))
            fid = "%s-%d" % (stem, i)
            fd = os.open(os.path.join(self.files_dir, fid + "__" + name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            out.append({"id": fid, "name": name, "size": len(data)})
        return out

    def _file_path(self, fid):
        if not re.fullmatch(r"[0-9a-f]{16}-\d", str(fid)):
            raise RadioError("File not found.")
        for n in os.listdir(self.files_dir):
            if n.startswith(fid + "__"):
                return os.path.join(self.files_dir, n), n.split("__", 1)[1]
        raise RadioError("File not found.")

    def files(self):
        out = []
        for n in os.listdir(self.files_dir):
            if "__" in n:
                st = os.stat(os.path.join(self.files_dir, n))
                out.append({"id": n.split("__", 1)[0], "name": n.split("__", 1)[1], "size": st.st_size, "t": st.st_mtime})
        return sorted(out, key=lambda f: -f["t"])

    def file(self, file_id):
        path, name = self._file_path(file_id)
        with open(path, "rb") as fh:
            return {"name": name, "data_b64": base64.b64encode(fh.read()).decode()}

    def forget_file(self, file_id):
        os.remove(self._file_path(file_id)[0])
        return True

    # ---- pages: text pages that some nodes serve (Nomad Network). The answer comes later, as a "page" event.
    def _heard_pages(self, dest_hash, app_data):
        nid = self.RNS.hexrep(dest_hash, delimit=False)
        try:
            name = app_data.decode("utf-8", "replace")[:60] if app_data else ""
        except Exception:
            name = ""
        hops = self.RNS.Transport.hops_to(dest_hash)
        self.page_hosts[nid] = {"id": nid, "name": name or nid[:8], "t": time.time(), "hops": hops if hops < 128 else None}
        self.emit("page_nodes", None)

    def page_nodes(self):
        return sorted(self.page_hosts.values(), key=lambda n: -n["t"])

    def page_ask(self, node, path="/page/index.mu"):
        RNS = self.RNS
        path = str(path or "/page/index.mu")
        if not re.fullmatch(r"/(page|file)/[A-Za-z0-9_./ -]{1,200}", path) or ".." in path:
            raise RadioError("Invalid page address.")
        try:
            dest_hash = bytes.fromhex(node)
        except ValueError:
            raise RadioError("Invalid Reticulum address.")
        ident = RNS.Identity.recall(dest_hash)
        if ident is None:
            RNS.Transport.request_path(dest_hash)
            raise RadioError("That node's key is not known yet. It has been requested. Try again after the node has announced itself.")
        self.asked += 1
        ask = self.asked

        def fail(words):
            self.emit("page", {"ask": ask, "node": node, "path": path, "ok": False, "error": words})

        def answer(receipt):
            r = receipt.response
            try:
                if isinstance(r, (list, tuple)) and len(r) == 2 and isinstance(r[1], (bytes, bytearray)):      # a file: [name, bytes]
                    if len(r[1]) > self.MAX_FILE:
                        return fail("That file is larger than %s." % _size(self.MAX_FILE))
                    name = _safe(r[0].decode("utf-8", "replace") if isinstance(r[0], bytes) else str(r[0]))
                    fid = "%016x-0" % (int(time.time() * 1000) & 0xffffffffffffffff)
                    fd = os.open(os.path.join(self.files_dir, fid + "__" + name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(r[1])
                    self.emit("page", {"ask": ask, "node": node, "path": path, "ok": True, "file": {"id": fid, "name": name, "size": len(r[1])}})
                elif isinstance(r, (bytes, bytearray)):
                    self.emit("page", {"ask": ask, "node": node, "path": path, "ok": True, "text": bytes(r[:400000]).decode("utf-8", "replace")})
                else:
                    fail("Page not found on that node.")
            except Exception as e:
                fail(str(e)[:200])

        def ask_it(link):
            link.request(path, data=None, response_callback=answer, failed_callback=lambda r: fail("The node did not respond."), timeout=60)

        link = self.links.get(node)
        if link is not None and link.status == RNS.Link.ACTIVE:
            ask_it(link)
        else:
            dest = RNS.Destination(ident, RNS.Destination.OUT, RNS.Destination.SINGLE, "nomadnetwork", "node")
            link = self.links[node] = RNS.Link(dest, established_callback=ask_it, closed_callback=lambda l: self.links.pop(node, None))

            def give_up():
                if link.status != RNS.Link.ACTIVE and self.links.get(node) is link:
                    self.links.pop(node, None)
                    link.teardown()
                    fail("Could not establish a link to that node.")
            t = threading.Timer(45, give_up)
            t.daemon = True
            t.start()
        return {"ask": ask}

    # ---- a node that holds messages for peers that are away, and hands ours over when we ask
    def _heard_store(self, dest_hash, app_data):
        nid = self.RNS.hexrep(dest_hash, delimit=False)
        try:
            if app_data and not self.LXMF.pn_announce_data_is_valid(app_data):
                return
            name = self.LXMF.pn_name_from_app_data(app_data) if app_data else None
        except Exception:
            name = None
        hops = self.RNS.Transport.hops_to(dest_hash)
        self.stores[nid] = {"id": nid, "name": name or nid[:8], "t": time.time(), "hops": hops if hops < 128 else None}

    def propagation(self):
        now = self.router.get_outbound_propagation_node()
        return {"node": self.RNS.hexrep(now, delimit=False) if now else None, "heard": sorted(self.stores.values(), key=lambda n: -n["t"]),
                "progress": float(getattr(self.router, "propagation_transfer_progress", 0) or 0), "last": getattr(self.router, "propagation_transfer_last_result", None)}

    def set_propagation(self, node=None):
        if node:
            try:
                h = bytes.fromhex(node)
            except ValueError:
                raise RadioError("Invalid Reticulum address.")
            if len(h) != 16:
                raise RadioError("Invalid Reticulum address.")
            self.router.set_outbound_propagation_node(h)
            with open(self.pn_file, "w") as fh:
                fh.write(node)
        else:
            self.router.outbound_propagation_node = None
            if os.path.isfile(self.pn_file):
                os.remove(self.pn_file)
        return self.propagation()

    def sync(self):
        if self.router.get_outbound_propagation_node() is None:
            raise RadioError("Select a propagation node first.")
        self.router.request_messages_from_propagation_node(self.identity)
        return "Sync requested. Waiting messages will arrive from the propagation node."

    def action(self, name):
        if name != "announce":
            raise RadioError("Unknown action.")
        self.router.announce(self.dest.hash)
        return "announced"
