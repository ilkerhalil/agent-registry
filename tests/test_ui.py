"""`/ui`: sayfa ve statik dosyalar servis ediliyor, veri sunucudan gömülmüyor."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "agent_registry" / "web"


def test_ui_serves_the_page(client):
    response = client.get("/ui")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Connect to a registry" in response.text
    assert "/ui/app.js" in response.text
    assert "/ui/merkle.js" in response.text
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

    for name in ("index.html", "app.js", "merkle.js", "style.css"):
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


def test_every_tab_is_a_route_the_router_knows(client):
    """Sekme çubuğu ile router ayrışırsa sekme boş bir sayfaya gider."""
    page = client.get("/ui").text
    script = client.get("/ui/app.js").text
    tabs = [
        line.split('"')[1].removeprefix("#/") for line in page.splitlines() if 'href="#/' in line
    ]

    assert tabs, "sekme yok"
    for tab in tabs:
        # overview varsayılan dal; diğer her sekme adlandırılmış bir rota olmalı.
        if tab == "overview":
            assert "viewOverview(main)" in script
            continue
        assert f'head === "{tab}"' in script, f"router {tab} rotasını tanımıyor"


def test_the_transparency_tab_verifies_in_the_browser(anon_client):
    """Kök ve kanıt yardımcıları istemcide; sunucu 'kanıt geçerli mi' diye sorulmuyor."""
    script = anon_client.get("/ui/app.js").text
    merkle = anon_client.get("/ui/merkle.js").text

    assert "foldToRoot" in merkle
    assert "sha256Hex(`node:${left}|${right}`)" in merkle
    assert "Check inclusion" in script
    # Sunucudan gelen kanıt katlanır, sonra kökle karşılaştırılır.
    assert "body.root_hash" in script


def test_the_catalogs_view_can_show_where_a_tool_comes_from():
    """Sunucu ve şema gözlemi ekranda: rozet, geçmiş ve 'kim bildirdi' olmadan drift görünmez."""
    source = (WEB / "app.js").read_text(encoding="utf-8")

    assert "/v1/catalogs/servers" in source
    assert "/observations" in source
    assert "Schema history" in source
    assert 'text: "MCP servers"' in source


def test_the_servers_table_tells_pending_apart_from_revoked():
    """Federasyondan gelen satır `pending`; onu "frozen" diye göstermek yanlış soruyu sordurur.

    Ayrıca `source` kolonu olmadan "bunu kim getirdi" sorusu konsolda cevapsız kalır.
    """
    source = (WEB / "app.js").read_text(encoding="utf-8")

    assert '"Source"' in source
    assert 'row.status === "pending" ? "pending" : "rejected"' in source
    assert 'row.source ? el("code", { text: row.source }) : "manual"' in source


def test_the_unfreeze_button_does_not_approve_its_own_request():
    """İki aktör kuralı: aynı anahtarla açılan talep onaylanamaz (409 self_approval)."""
    source = (WEB / "app.js").read_text(encoding="utf-8")

    assert "a different security key must approve" in source
    assert "Approve it now as security?" not in source
    assert "request.reused" in source
