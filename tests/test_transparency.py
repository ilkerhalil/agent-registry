"""Şeffaflık defteri: Merkle kökü, dahil etme kanıtı, imzalı kök.

İki katman test edilir: saf Merkle fonksiyonları (hiç DB yok) ve gerçek audit
satırları üzerinden API. Kanıtın anlamı şu: "bu satır, yayımlanan kökte var".
"""

from __future__ import annotations

import json

import pytest

from agent_registry.config import get_settings
from agent_registry.signers import HmacSigner
from agent_registry.transparency import (
    EMPTY_ROOT,
    consistency_proof,
    inclusion_proof,
    leaf_hash,
    merkle_root,
    root_payload,
    verify_consistency,
    verify_inclusion,
)

BASE = "/v1/agents/denizbank/claim-triage"


def _leaf(n: int) -> dict:
    return {
        "id": n,
        "actor": "ci-bot",
        "action": "version.create",
        "object_type": "version",
        "object_id": f"denizbank/claim-triage/2.3.{n}",
        "before_hash": None,
        "after_hash": "sha256:" + f"{n:064x}",
        "ts": "2026-12-03T10:00:00+00:00",
    }


# -- saf Merkle --------------------------------------------------------------


def test_empty_tree_has_a_defined_root() -> None:
    assert merkle_root([]) == EMPTY_ROOT


def test_single_leaf_root_is_the_leaf() -> None:
    leaves = [leaf_hash(_leaf(1))]
    assert merkle_root(leaves) == leaves[0]


@pytest.mark.parametrize("size", [1, 2, 3, 4, 5, 7, 8])
def test_every_leaf_has_a_verifiable_proof(size: int) -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(size)]
    root = merkle_root(leaves)

    for index, leaf in enumerate(leaves):
        proof = inclusion_proof(leaves, index)
        assert verify_inclusion(leaf, index, proof, root), f"size={size} index={index}"


def test_a_changed_leaf_no_longer_verifies() -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(4)]
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 2)

    tampered = leaf_hash(_leaf(99))
    assert not verify_inclusion(tampered, 2, proof, root)


def test_a_tampered_proof_step_is_rejected() -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(4)]
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 1)
    proof[0] = {"side": proof[0]["side"], "hash": "sha256:" + "0" * 64}

    assert not verify_inclusion(leaves[1], 1, proof, root)


def test_proof_for_an_out_of_range_index_is_an_error() -> None:
    with pytest.raises(IndexError):
        inclusion_proof([leaf_hash(_leaf(1))], 5)


def test_root_is_deterministic_and_order_sensitive() -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(3)]
    assert merkle_root(leaves) == merkle_root(list(leaves))
    assert merkle_root(leaves) != merkle_root(list(reversed(leaves)))


def test_root_payload_is_canonical() -> None:
    first = root_payload(3, "sha256:abc", "2026-12-03T10:00:00+00:00")
    second = root_payload(3, "sha256:abc", "2026-12-03T10:00:00+00:00")
    assert first == second
    assert json.loads(first)["tree_size"] == 3


# -- API ---------------------------------------------------------------------


def _security_verifier() -> HmacSigner:
    return HmacSigner(get_settings().registry_signing_key)


def test_root_is_signed_and_verifiable(security_client):
    response = security_client.get("/v1/transparency/root")
    assert response.status_code == 200
    body = response.json()

    assert body["tree_size"] >= 0
    _security_verifier().verify(
        root_payload(body["tree_size"], body["root_hash"], body["signed_at"]), body["signature"]
    )


def test_root_grows_when_a_new_audit_event_lands(client, security_client):
    before = security_client.get("/v1/transparency/root").json()

    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa yönlendirir",
        },
    )

    after = security_client.get("/v1/transparency/root").json()
    assert after["tree_size"] == before["tree_size"] + 1
    assert after["root_hash"] != before["root_hash"]


def test_proof_for_a_real_audit_event_verifies(client, security_client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa yönlendirir",
        },
    )
    events = security_client.get("/v1/audit", params={"object_type": "agent"}).json()["events"]
    audit_id = events[-1]["id"]

    response = security_client.get("/v1/transparency/proof", params={"audit_id": audit_id})
    assert response.status_code == 200
    body = response.json()

    assert body["audit_id"] == audit_id
    assert body["leaf"]["action"] == "agent.register"
    assert verify_inclusion(body["leaf_hash"], body["index"], body["proof"], body["root_hash"])
    assert body["leaf_hash"] == leaf_hash(body["leaf"])


def test_proof_for_an_unknown_event_is_404(security_client):
    assert (
        security_client.get("/v1/transparency/proof", params={"audit_id": 999_999}).status_code
        == 404
    )


def test_runtime_role_cannot_read_the_log(runtime_client):
    assert runtime_client.get("/v1/transparency/root").status_code == 403


# -- tutarlılık kanıtı -------------------------------------------------------


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13])
def test_every_prefix_is_consistent_with_the_current_tree(size: int) -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(size)]

    for from_size in range(1, size + 1):
        proof = consistency_proof(leaves, from_size)
        assert verify_consistency(
            from_size, merkle_root(leaves[:from_size]), size, merkle_root(leaves), proof
        ), f"from={from_size} to={size}"


def test_identical_trees_need_no_proof() -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(3)]
    assert consistency_proof(leaves, 3) == []
    assert verify_consistency(3, merkle_root(leaves), 3, merkle_root(leaves), [])


def test_a_rewritten_history_is_caught() -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(6)]
    proof = consistency_proof(leaves, 3)

    # Aynı boyutta ama farklı içerik: eski kök iddiası tutmuyor.
    rewritten = [*leaves[:2], leaf_hash(_leaf(99)), *leaves[3:]]
    assert not verify_consistency(3, merkle_root(rewritten[:3]), 6, merkle_root(leaves), proof)
    assert not verify_consistency(3, merkle_root(rewritten[:3]), 6, merkle_root(rewritten), proof)


def test_a_truncated_proof_is_rejected() -> None:
    leaves = [leaf_hash(_leaf(n)) for n in range(6)]
    proof = consistency_proof(leaves, 4)
    assert verify_consistency(4, merkle_root(leaves[:4]), 6, merkle_root(leaves), proof)
    if proof:
        assert not verify_consistency(
            4, merkle_root(leaves[:4]), 6, merkle_root(leaves), proof[:-1]
        )


def test_the_api_proves_that_yesterday_is_a_prefix_of_today(client, security_client) -> None:
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa yönlendirir",
        },
    )
    grown_at = security_client.get("/v1/transparency/root").json()["tree_size"]
    client.post(
        "/v1/agents",
        json={
            "name": "policy-qa",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Poliçe sorularını yanıtlar",
        },
    )

    body = security_client.get(
        "/v1/transparency/consistency", params={"from_size": grown_at}
    ).json()

    assert body["from_size"] == grown_at
    assert body["tree_size"] == grown_at + 1
    assert verify_consistency(
        body["from_size"], body["from_root"], body["tree_size"], body["root_hash"], body["proof"]
    )
    _security_verifier().verify(
        root_payload(body["tree_size"], body["root_hash"], body["signed_at"]), body["signature"]
    )


def test_consistency_rejects_an_out_of_range_size(client, security_client) -> None:
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa yönlendirir",
        },
    )
    tree_size = security_client.get("/v1/transparency/root").json()["tree_size"]
    assert (
        security_client.get(
            "/v1/transparency/consistency", params={"from_size": tree_size + 5}
        ).status_code
        == 422
    )


def test_runtime_role_cannot_ask_for_consistency(runtime_client) -> None:
    assert (
        runtime_client.get("/v1/transparency/consistency", params={"from_size": 1}).status_code
        == 403
    )
