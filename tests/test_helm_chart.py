"""Helm chart: chart metadatası ve webhook bağlantıları."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "ops" / "k8s" / "helm" / "agent-registry"


def test_chart_metadata_and_values_parse():
    chart = yaml.safe_load((CHART / "Chart.yaml").read_text(encoding="utf-8"))
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))

    assert chart["apiVersion"] == "v2"
    assert chart["name"] == "agent-registry"
    assert values["existingSecret"]
    assert values["admission"]["failurePolicy"] == "Fail"


def test_templates_wire_the_admission_webhook():
    text = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted((CHART / "templates").glob("*.yaml"))
    )

    assert "kind: ValidatingWebhookConfiguration" in text
    assert "agent_registry.admission:app" in text
    assert "path: /validate" in text
    assert "failurePolicy: {{ .Values.admission.failurePolicy }}" in text
    assert 'resources: ["pods"]' in text
