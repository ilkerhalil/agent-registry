"""Admission webhook karar mantığı."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agent_registry.admission import ANNOTATIONS, create_app, decide


def _review(annotations: dict | None = None, uid: str = "uid-1") -> dict:
    return {
        "apiVersion": "admission.k8s.io/v1",
        "kind": "AdmissionReview",
        "request": {
            "uid": uid,
            "object": {"metadata": {"annotations": annotations or {}}},
        },
    }


def _annotations(**overrides) -> dict:
    values = {
        ANNOTATIONS["agent"]: "claim-triage",
        ANNOTATIONS["tenant"]: "denizbank",
        ANNOTATIONS["env"]: "prod",
        ANNOTATIONS["version"]: "2.3.1",
        ANNOTATIONS["manifest-hash"]: "sha256:abc",
    }
    values.update(overrides)
    return values


def _resolver(**overrides):
    resolved = {
        "agent": "claim-triage",
        "tenant": "denizbank",
        "env": "prod",
        "version": "2.3.1",
        "manifest_hash": "sha256:abc",
    }
    resolved.update(overrides)
    return lambda _tenant, _agent, _env: resolved


def test_matching_annotations_are_allowed():
    response = decide(_review(_annotations()), _resolver())

    assert response["response"]["allowed"] is True
    assert response["response"]["uid"] == "uid-1"


def test_missing_annotation_is_denied():
    annotations = _annotations()
    annotations.pop(ANNOTATIONS["manifest-hash"])

    response = decide(_review(annotations), _resolver())

    assert response["response"]["allowed"] is False
    assert "manifest-hash" in response["response"]["status"]["message"]


def test_version_mismatch_is_denied():
    response = decide(_review(_annotations(**{ANNOTATIONS["version"]: "9.9.9"})), _resolver())

    assert response["response"]["allowed"] is False
    assert "version" in response["response"]["status"]["message"]


def test_hash_mismatch_is_denied():
    response = decide(
        _review(_annotations(**{ANNOTATIONS["manifest-hash"]: "sha256:other"})),
        _resolver(),
    )

    assert response["response"]["allowed"] is False
    assert "manifest-hash" in response["response"]["status"]["message"]


def test_registry_failure_is_denied():
    def broken(_tenant, _agent, _env):
        raise RuntimeError("registry down")

    response = decide(_review(_annotations()), broken)

    assert response["response"]["allowed"] is False
    assert "registry resolve failed" in response["response"]["status"]["message"]


def test_http_endpoint_returns_an_admission_review():
    client = TestClient(create_app(resolve=_resolver()))

    r = client.post("/validate", json=_review(_annotations()))

    assert r.status_code == 200
    assert r.json()["response"]["allowed"] is True
    assert client.get("/healthz").json() == {"status": "ok"}
