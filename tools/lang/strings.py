"""Collects every English sentence a person may see, for translators.

    cd web && node tools/svelte-strings.mjs > /tmp/page.json && cd .. && python tools/lang/strings.py /tmp/page.json > strings.json

Sources: the page (through the list made by web/tools/svelte-strings.mjs), what the server says (errors, notes,
names of things) and the plugins shipped as single files. A place where a value is put in is written {0}, {1}...
"""
import ast, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKIP = re.compile(r"^(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|PRAGMA|BEGIN|WITH)\b|^<\?xml|^<[a-zA-Z_!]|^https?://|^[A-Za-z-]+: [a-z-]+/|^Bearer |^MeshFu \(|%Y|^\s*$")
FORMAT = re.compile(r"%(\([a-z_]+\))?[-+0 #]*\d*(\.\d+)?[sdifrx]")


def wordy(s):
    return re.search(r"[A-Za-z]{2}", re.sub(r"\{\d+\}", "", s)) is not None


def sentence(s):
    t = s.strip()
    return wordy(t) and not SKIP.search(t) and (re.search(r"[A-Za-z] [A-Za-z(]", t) is not None and re.match(r"[A-Z\"'(»]", t) is not None or re.fullmatch(r"[A-Z][a-z]{2,}[a-z…:.!?]*", t) is not None)


def numbered(s):
    n = [0]

    def one(_m):
        n[0] += 1
        return "{%d}" % (n[0] - 1)
    return FORMAT.sub(one, s.replace("%%", "\0")).replace("\0", "%")


def from_python(path, out):
    tree = ast.parse(open(path, encoding="utf-8").read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant):
            docs.add(id(node.body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            s, n = "", 0
            for part in node.values:
                if isinstance(part, ast.Constant):
                    s += str(part.value)
                    docs.add(id(part))
                else:
                    s += "{%d}" % n
                    n += 1
            if sentence(s):
                out.add(s)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and "\n" not in node.value and len(node.value) < 600:
            s = numbered(node.value)
            if sentence(s):
                out.add(s)


def from_plugin(path, out):
    text = open(path, encoding="utf-8").read()
    for m in re.finditer(r"<!--\s*(name|about):\s*(.+?)\s*-->", text[:3000]):
        out.add(m.group(2).strip())
    for m in re.finditer(r"<!--\s*option:\s*(.+?)\s*-->", text[:6000]):
        for part in m.group(1).split("|"):
            part = part.strip()
            if sentence(part):
                out.add(part)
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", text, re.S)
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", re.sub(r"<!--.*?-->", " ", text, flags=re.S), flags=re.S)
    for piece in re.split(r"<[^>]+>", body):
        piece = " ".join(piece.split())
        if len(piece) > 1 and wordy(piece):
            out.add(piece)
    for m in re.finditer(r"(?:placeholder|title|aria-label)=\"([^\"]+)\"", body):
        out.add(m.group(1))
    for js in scripts:
        for m in re.finditer(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\]|\\.)*)`", js):
            s = next(g for g in m.groups() if g is not None)
            n = [0]

            def one(_m):
                n[0] += 1
                return "{%d}" % (n[0] - 1)
            s = re.sub(r"\$\{[^}]*\}", one, re.sub(r"\\(['\"`])", r"\1", s))
            if sentence(s) and "\\" not in s and "<" not in s:
                out.add(s)


def main():
    out = set(json.load(open(sys.argv[1], encoding="utf-8"))) if len(sys.argv) > 1 else set()
    for folder, _d, names in os.walk(os.path.join(ROOT, "meshfu")):
        if "static" in folder or "__pycache__" in folder:
            continue
        for n in sorted(names):
            p = os.path.join(folder, n)
            if n.endswith(".py"):
                from_python(p, out)
            elif n.endswith(".html") and os.path.basename(folder) == "plugins":
                from_plugin(p, out)
    out = sorted(" ".join(s.split()) for s in out if 1 < len(s.strip()) < 700)
    json.dump(sorted(set(out)), sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
