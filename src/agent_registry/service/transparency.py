"""Şeffaflık kökü ve dahil etme kanıtı (API katmanı).

Kök her istendiğinde yeniden hesaplanır: defter küçük (denetim olayları), ve
önbelleğe alınmış bir kök, arkasına satır eklendiğinde yalan söylerdi.
"""

from __future__ import annotations

from datetime import UTC, datetime

from .. import store
from ..config import get_settings
from ..signers import get_signer
from ..transparency import (
    consistency_proof,
    inclusion_proof,
    leaf_hash,
    leaf_payload,
    merkle_root,
    root_payload,
)
from .common import RegistryError


def root() -> dict:
    rows = store.audit_tree_rows()
    leaves = [leaf_hash(row) for row in rows]
    root_hash = merkle_root(leaves)
    signed_at = datetime.now(UTC).isoformat()
    signature = get_signer(get_settings()).sign(root_payload(len(leaves), root_hash, signed_at))
    return {
        "tree_size": len(leaves),
        "root_hash": root_hash,
        "signed_at": signed_at,
        "signature": signature,
    }


def proof(audit_id: int) -> dict:
    rows = store.audit_tree_rows()
    index = next((i for i, row in enumerate(rows) if int(row["id"]) == audit_id), None)
    if index is None:
        raise RegistryError(
            f"audit event {audit_id} does not exist", status=404, code="audit_not_found"
        )

    leaves = [leaf_hash(row) for row in rows]
    return {
        "audit_id": audit_id,
        "index": index,
        "leaf": leaf_payload(rows[index]),
        "leaf_hash": leaves[index],
        "proof": inclusion_proof(leaves, index),
        **root(),
    }


def consistency(from_size: int) -> dict:
    """Eski kökün bugünkü kökün ön eki olduğunu kanıtlar.

    `from_root` istemcinin sakladığı kökle karşılaştırılır: aynıysa aradaki
    satırlar silinmemiş, yalnız eklenmiştir.
    """
    rows = store.audit_tree_rows()
    leaves = [leaf_hash(row) for row in rows]
    if not 1 <= from_size <= len(leaves):
        raise RegistryError(
            f"from_size {from_size} is outside a tree of size {len(leaves)}",
            status=422,
            code="invalid_from_size",
        )
    return {
        "from_size": from_size,
        "from_root": merkle_root(leaves[:from_size]),
        "proof": consistency_proof(leaves, from_size),
        **root(),
    }
