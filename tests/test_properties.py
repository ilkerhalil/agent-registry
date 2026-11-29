"""Property testleri: imza, kanonik JSON ve grant sözleşmeleri."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agent_registry.artifacts import canonical_bytes
from agent_registry.grants import issue_grant, require_scopes, verify_grant
from agent_registry.signers import HmacSigner
from agent_registry.signing import SignatureError, sign, verify

KEYS = st.text(min_size=1, max_size=40)
PAYLOADS = st.text(min_size=0, max_size=200)
SCOPES = st.lists(
    st.text(min_size=1, max_size=20).filter(lambda value: ":" not in value),
    unique=True,
    max_size=8,
)


@settings(max_examples=50)
@given(PAYLOADS, KEYS)
def test_sign_verify_roundtrip(payload, key):
    signature = sign(payload, key)

    verify(payload, signature, key)


@settings(max_examples=30)
@given(PAYLOADS, KEYS)
def test_any_tampered_payload_is_rejected(payload, key):
    signature = sign(payload, key)

    with pytest.raises(SignatureError):
        verify(payload + "x", signature, key)


@settings(max_examples=30)
@given(
    st.dictionaries(
        st.text(min_size=1, max_size=8),
        st.integers(),
        max_size=8,
    )
)
def test_canonical_bytes_ignore_key_order(payload):
    reversed_payload = dict(reversed(list(payload.items())))

    assert canonical_bytes(payload) == canonical_bytes(reversed_payload)


@settings(max_examples=30)
@given(SCOPES)
def test_grant_roundtrip_preserves_scopes(scopes):
    key = "property-key"
    grant = issue_grant(
        signer=HmacSigner(key),
        agent="claim-triage",
        tenant="denizbank",
        version="2.3.1",
        env="prod",
        scopes=scopes,
        audience=["claims-service"],
        expires_at=datetime.now(UTC) + timedelta(seconds=60),
    )

    claims = verify_grant(grant["token"], HmacSigner(key), audience="claims-service")
    require_scopes(claims, *scopes)

    assert claims["scopes"] == sorted(scopes)
