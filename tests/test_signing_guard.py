"""İmza yapılandırılmadığında API'nin davranışı: sessiz 500 değil, açık 503."""

from agent_registry.config import get_settings


def test_transparency_root_without_signing_key(security_client, monkeypatch):
    monkeypatch.delenv("REGISTRY_SIGNING_KEY", raising=False)
    get_settings.cache_clear()
    try:
        response = security_client.get("/v1/transparency/root")
    finally:
        get_settings.cache_clear()

    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "signer_unavailable"
    assert "signing is not configured" in body["message"]
