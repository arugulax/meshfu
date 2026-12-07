from fastapi.testclient import TestClient
from meshfu.api.app import create_app
from meshfu.config import Config
from meshfu import licenses

H = {"Authorization": "Bearer tok"}


def test_licenses_and_notices(tmp_path):
    with TestClient(create_app(Config(data_dir=str(tmp_path), demo=True, token="tok"))) as c:
        s = c.get("/api/upkeep/licenses", headers=H).json()
        assert s["license"].startswith("GNU General Public License, version 3")
        names = {p["name"].lower() for p in s["server"]}
        assert {"fastapi", "uvicorn"} <= names and "meshfu" not in names and all(p["license"] for p in s["server"])
        page = {p["name"]: p["license"] for p in s["page"]}
        assert page["maplibre-gl"] == "BSD-3-Clause" and page["emoji-picker-element"] == "Apache-2.0" and "svelte" in page and "vite" not in page      # what ships, not the build tools
        assert {"OpenStreetMap", "GeoNames", "Mesh-Tac-Toe"} <= {x["name"] for x in s["credits"]} and any("MECP" in x["name"] for x in s["credits"])
        assert s["conditions"][0]["terms"] == "Reticulum License" and "harm to human beings" in s["conditions"][0]["text"]
        text = c.get("/api/upkeep/licenses.txt", headers=H).text
        assert "GNU GENERAL PUBLIC LICENSE" in text and "Version 3, 29 June 2007" in text                  # MeshFu's own license, in full
        assert "MapLibre contributors" in text and "Apache License" in text                                # the page's parts with their texts
        assert "Conditions of use that come with a module" in text and "© OpenStreetMap contributors" in text
        assert c.get("/api/upkeep/licenses").status_code == 401


def test_a_part_without_its_own_license_text_says_so():
    text = licenses.notices()
    assert "---- " in text and "(This package carries no license text of its own" in text or all(r["text"] for r in licenses.server_parts(True))
    assert licenses.EXTRA_TEXT["rns"].startswith("Reticulum License") and "2020-2026" in licenses.EXTRA_TEXT["lxmf"]
