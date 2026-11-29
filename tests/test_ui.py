"""Salt-okunur UI kabuğu."""

from __future__ import annotations


def test_ui_is_served_without_authentication(anon_client):
    r = anon_client.get("/ui")

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Agent Registry" in r.text


def test_ui_has_no_write_paths(anon_client):
    html = anon_client.get("/ui").text

    for method in ("POST", "PUT", "DELETE"):
        assert method not in html


def test_ui_embeds_no_credentials(anon_client):
    html = anon_client.get("/ui").text

    assert "Bearer " in html  # kullanıcının girdiği anahtar ile çağırır
    assert "REGISTRY_API_KEYS" not in html
