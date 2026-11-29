"""Şema korumaları: audit append-only ve sürüm kimliği değişmezliği."""

from __future__ import annotations

import pytest

from agent_registry import store
from agent_registry.db import pool

from .conftest import MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _version(client, name="claim-triage"):
    client.post(
        "/v1/agents",
        json={
            "name": name,
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    agent = store.get_agent("denizbank", name)
    return store.get_version(agent["id"], "2.3.1")


def test_audit_event_cannot_be_truncated():
    with pool().connection() as conn:
        with pytest.raises(Exception, match="append-only"):
            conn.execute("TRUNCATE audit_event CASCADE")


def test_audit_event_truncate_is_allowed_in_maintenance_mode():
    with pool().connection() as conn:
        conn.execute("SET LOCAL registry.maintenance = 'on'")
        conn.execute("TRUNCATE audit_event CASCADE")
        conn.commit()


def test_version_identity_columns_are_immutable(client):
    version = _version(client)

    with pool().connection() as conn:
        with pytest.raises(Exception, match="identity columns"):
            conn.execute(
                "UPDATE agent_version SET semver = '9.9.9' WHERE id = %s",
                (version["id"],),
            )


def test_version_state_and_eval_fields_still_update(client):
    version = _version(client)

    with pool().connection() as conn:
        conn.execute(
            "UPDATE agent_version SET state = 'validated' WHERE id = %s",
            (version["id"],),
        )
        conn.commit()

    assert store.get_version(version["agent_id"], "2.3.1")["state"] == "validated"
