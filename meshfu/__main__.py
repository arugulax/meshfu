"""meshfu            run the server
meshfu break-glass [--role operator|admin] [--minutes N]   generate a one-time emergency sign-in code (run on the server itself)
meshfu add-admin NAME         create an administrator account (prompts for the password)
meshfu migrate [STEP]         migrate the database to a schema step (default: the latest)
meshfu import-multimesh DIR   import a Multimesh data folder into a new installation (the folder is not modified)
meshfu places fetch us|world  download and import place-name files (us: Census Gazetteer; world: GeoNames cities)
meshfu places add FILE        import a place-name file already on this machine (.txt or .zip, either format)
meshfu places                 show which place names are stored
meshfu translate fetch LANG...  download translation models to and from English (for example: es fr) for the Translation plugin
meshfu translate add FILE     install a translation model file already on this machine (.argosmodel)
meshfu translate              show which translation models are installed
meshfu backup FILE            back up this entire installation to one file (it contains keys: keep it safe)
meshfu restore FILE [--replace]   restore a backup (stop the server first)"""
import argparse, getpass, sys

from .config import from_env


def main(argv=None):
    ap = argparse.ArgumentParser(prog="meshfu", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    g = sub.add_parser("break-glass")
    g.add_argument("--role", default="operator", choices=("operator", "admin"))
    g.add_argument("--minutes", type=int, default=30)
    a = sub.add_parser("add-admin")
    a.add_argument("name")
    m = sub.add_parser("migrate")
    m.add_argument("step", nargs="?", type=int)
    i = sub.add_parser("import-multimesh")
    i.add_argument("folder")
    pl = sub.add_parser("places")
    pl.add_argument("what", nargs="?", choices=("fetch", "add"))
    pl.add_argument("arg", nargs="?")
    tr = sub.add_parser("translate")
    tr.add_argument("what", nargs="?", choices=("fetch", "add"))
    tr.add_argument("args", nargs="*")
    bk = sub.add_parser("backup")
    bk.add_argument("file")
    rs = sub.add_parser("restore")
    rs.add_argument("file")
    rs.add_argument("--replace", action="store_true")
    args = ap.parse_args(argv)
    cfg = from_env()

    if args.cmd == "places":
        from .services.places import Places, SOURCES
        places = Places(cfg.data_dir)
        try:
            if args.what == "fetch":
                if args.arg not in SOURCES:
                    sys.exit("Specify a source: " + " or ".join(SOURCES))
                print("%d places added (%s)." % (places.fetch(args.arg), SOURCES[args.arg][1]))
            elif args.what == "add":
                if not args.arg:
                    sys.exit("Specify a file.")
                print("%d places added." % places.add_file(args.arg))
        except OSError as e:
            sys.exit("Failed: %s" % e)
        st = places.status()
        print("%d places stored%s" % (st["places"], "".join("\n  %s: %d%s" % (x["name"], x["rows"], (" (" + x["credit"] + ")") if x["credit"] else "") for x in st["sources"])))
        return

    if args.cmd == "translate":
        from .services.translate import Translate, TranslateError
        t = Translate(cfg.data_dir)
        try:
            if args.what == "fetch":
                if not args.args:
                    sys.exit("Give one or more language codes, for example: es fr")
                print("Installed: " + ", ".join("%s to %s" % p for p in t.fetch(args.args)))
            elif args.what == "add":
                if not args.args:
                    sys.exit("Give the model file.")
                print("Installed: %s to %s" % t.add_file(args.args[0]))
        except (OSError, TranslateError) as e:
            sys.exit("That did not work: %s" % e)
        st = t.status()
        print("Engine %s. Models: %s" % ("installed" if st["engine"] else "NOT installed (pip install ctranslate2 sentencepiece py3langid)", ", ".join(p["name"] for p in st["pairs"]) or "none"))
        return

    if args.cmd in ("backup", "restore"):
        from .core import backup
        try:
            if args.cmd == "backup":
                print("Backup written to %s. It contains keys and password hashes: protect it like a key." % backup.make(cfg, args.file))
            else:
                print("Restored: " + ", ".join(backup.restore(cfg, args.file, args.replace)))
        except (OSError, ValueError) as e:
            sys.exit(str(e))
        return

    if args.cmd == "import-multimesh":
        from .core.store import Store
        from .importer import import_multimesh
        try:
            done = import_multimesh(Store(cfg.db_path), args.folder)
        except ValueError as e:
            sys.exit(str(e))
        print("Imported: " + ", ".join("%d %s" % (n, k) for k, n in done.items()))
        return

    if args.cmd in ("break-glass", "add-admin", "migrate"):
        from .core.auth import Auth, AuthError
        from .core.store import Store
        store = None
        try:
            if args.cmd != "migrate":
                store = Store(cfg.db_path)
            if args.cmd == "break-glass":
                code = Auth(store).glass_issue(args.role, args.minutes, by="console:" + getpass.getuser())
                print("Emergency sign-in code (works once, within 15 minutes; gives %s for %d minutes):\n\n    %s\n\n"
                      "The creation and use of this code are recorded in the audit log for the administrators." % (args.role, args.minutes, code))
            elif args.cmd == "add-admin":
                pw = getpass.getpass("Password for %s: " % args.name)
                Auth(store).add_account(args.name, "admin", pw, by="console:" + getpass.getuser())
                print("Administrator %s added." % args.name)
            else:
                store = Store(cfg.db_path)
                store.migrate(args.step)
                print("Database at schema step %d." % store.version())
        except AuthError as e:
            sys.exit(str(e))
        return

    import uvicorn
    from .api.app import create_app
    if cfg.tls == "self" and not cfg.tls_cert:
        from .core import webcert
        cfg.tls_cert, cfg.tls_key, _ca = webcert.ensure(cfg.data_dir, cfg.host, cfg.tls_names)
    # one server per data folder: a second one on the same database (the same folder started twice, by hand and by a
    # container, say) would have both writing it and both holding the radios
    import fcntl, os
    os.makedirs(cfg.data_dir, exist_ok=True)
    try:
        guard = open(os.path.join(cfg.data_dir, "server.lock"), "a")
    except OSError as e:
        sys.exit("MeshFu cannot write to its data folder (%s): %s. If it was last run as another user (in a container, say), give the folder back to this one." % (cfg.data_dir, e.strerror or e))
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("Another MeshFu server is already running on this data folder (%s). Stop it first." % cfg.data_dir)
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, ssl_certfile=cfg.tls_cert or None, ssl_keyfile=cfg.tls_key or None, log_level="info",
                timeout_graceful_shutdown=10)       # a stop does not wait for ever on pages that stay open


if __name__ == "__main__":
    main()
