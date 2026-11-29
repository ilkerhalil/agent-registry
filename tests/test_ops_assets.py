"""Operasyon varlıkları: alarm kuralları ve pano geçerli olmalı."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_prometheus_alerts_cover_the_key_signals():
    rules = yaml.safe_load((ROOT / "ops" / "prometheus" / "alerts.yml").read_text(encoding="utf-8"))
    group = rules["groups"][0]
    names = {rule["alert"] for rule in group["rules"]}

    assert group["name"] == "agent-registry"
    assert {
        "AgentRegistryRuntimeCoverageLow",
        "AgentRegistryNoResolves",
        "AgentRegistryBlockedVersions",
    } <= names


def test_k6_script_targets_the_resolve_path():
    script = (ROOT / "ops" / "k6" / "resolve.js").read_text(encoding="utf-8")

    assert "/resolve" in script
    assert "thresholds" in script
    assert "grant.token" in script


def test_grafana_dashboard_is_valid_json_with_panels():
    dashboard = json.loads(
        (ROOT / "ops" / "grafana" / "dashboard.json").read_text(encoding="utf-8")
    )

    assert dashboard["title"] == "Agent Registry"
    assert len(dashboard["panels"]) >= 3
    assert all("targets" in panel for panel in dashboard["panels"])
