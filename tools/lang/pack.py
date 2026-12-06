"""Makes a language file from the list of English sentences and a list of the same sentences in the language.

    python tools/lang/pack.py strings.json translated.json "Español" > meshfu/lang/es.json

A sentence left the same as the English is not written (what is missing stays English anyway)."""
import json, sys

en, to = json.load(open(sys.argv[1], encoding="utf-8")), json.load(open(sys.argv[2], encoding="utf-8"))
assert len(en) == len(to), "the two lists differ in length"
out = {"_name": sys.argv[3], "_note": "Made with tools/lang. Keys are the English sentences as written in the page and the server."}
for a, b in zip(en, to):
    if isinstance(b, str) and b.strip() and b != a:
        out[a] = b
json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
