"""`/ui`: sayfa ve statik dosyalar servis ediliyor, veri sunucudan gömülmüyor."""

from __future__ import annotations

from pathlib import Path


def test_ui_serves_the_page(client):
    response = client.get("/ui")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Connect to a registry" in response.text
    assert "/ui/app.js" in response.text
    assert "/ui/style.css" in response.text


def test_ui_serves_anonymously(anon_client):
    """Sayfa herkese açık; korunan şey API. Kapı, tarayıcıda anahtar girilince açılır."""
    for path in ("/ui", "/ui/app.js", "/ui/style.css"):
        assert anon_client.get(path).status_code == 200


def test_ui_assets_are_served(client):
    script = client.get("/ui/app.js")
    styles = client.get("/ui/style.css")

    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert ".innerHTML =" not in script.text  # veri asla markup'a çevrilmiyor
    assert "insertAdjacentHTML" not in script.text
    assert styles.status_code == 200
    assert "--mint" in styles.text


def test_ui_embeds_no_data_or_keys(client):
    """Sayfa boş bir kabuk: hiçbir ajan adı, hash veya anahtar gömülü değil."""
    page = client.get("/ui").text

    assert "claim-triage" not in page
    assert "sha256:" not in page
    assert "Bearer" not in page


def test_the_web_assets_live_inside_the_package():
    """Statik dosyalar paketin içinde olmalı; aksi hâlde kurulumdan sonra /ui 500 verir."""
    from agent_registry.web import WEB_DIR

    for name in ("index.html", "app.js", "style.css"):
        assert (WEB_DIR / name).is_file(), name


def test_the_wheel_carries_schema_and_catalogs(tmp_path):
    """Kurulu tekerlekte `docket init-db` ve `docket gate` çalışmalı.

    Şema/kataloglar `force-include` ile paket içine giriyor; girmezse hata ancak
    `pip install` sonrası, veritabanı olan bir makinede görünür.
    """
    from agent_registry.db import schema_dir
    from agent_registry.gate import load_catalogs

    assert list(schema_dir().glob("*.sql")), schema_dir()

    catalogs = load_catalogs(tmp_path / "yok")  # olmayan dizin → paketlenmiş varsayılan
    assert catalogs["tools"]["tools"], "paketlenmiş katalog boş"
    assert catalogs["models"]["models"]
    assert catalogs["teams"]["teams"]

    # Tekerleğe girişi sağlayan tek şey bu ayar; silinirse yukarıdaki iddia kaynak ağacında
    # geçmeye devam eder ve hata yalnız `pip install` sonrası görünür.
    import tomllib

    hatch = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    include = hatch["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert include["sql"] == "agent_registry/sql"
    assert include["catalogs"] == "agent_registry/catalogs"
