"""`/ui`: sayfa ve statik dosyalar servis ediliyor, veri sunucudan gömülmüyor."""

from __future__ import annotations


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
