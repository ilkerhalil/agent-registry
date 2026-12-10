"""Harcama raporu servisi: kiracı, ajan ve model kırılımı."""

from datetime import UTC, datetime

from .. import store
from .common import RegistryError


def _parse(value: str | None, field: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise RegistryError(
            f"{field} must be an ISO-8601 timestamp",
            status=422,
            code="invalid_window",
            detail={"field": field, "value": value},
        ) from exc
    if parsed.tzinfo is None:
        raise RegistryError(
            f"{field} must carry a timezone",
            status=422,
            code="invalid_window",
            detail={"field": field, "value": value},
        )
    return parsed


def spend(*, tenant: str, since: str | None = None, until: str | None = None) -> dict:
    start = _parse(since, "since")
    end = _parse(until, "until")
    if start and end and start >= end:
        raise RegistryError("since must be earlier than until", status=422, code="invalid_window")

    rows = store.spend_rows(tenant=tenant, since=start, until=end)
    total = store.spend_total(tenant=tenant, since=start, until=end)

    by_model: dict[str, dict] = {}
    for row in rows:
        model = row["model"] or "unknown"
        bucket = by_model.setdefault(
            model, {"model": model, "runs": 0, "cost_usd": 0.0, "unpriced": 0}
        )
        bucket["runs"] += row["runs"]
        bucket["cost_usd"] = round(bucket["cost_usd"] + row["cost_usd"], 8)
        bucket["unpriced"] += row["unpriced"]

    return {
        "tenant": tenant,
        "since": (start or total["first_run"]).isoformat() if total["first_run"] else None,
        "until": (end or total["last_run"]).isoformat() if total["last_run"] else None,
        "generated_at": datetime.now(UTC).isoformat(),
        "runs": total["runs"],
        "total_usd": round(total["cost_usd"], 8),
        "unpriced_runs": total["unpriced_runs"],
        "by_agent": rows,
        "by_model": sorted(by_model.values(), key=lambda item: item["cost_usd"], reverse=True),
    }
