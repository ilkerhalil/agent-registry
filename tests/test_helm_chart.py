"""Helm chart: chart metadatası ve webhook bağlantıları."""

from __future__ import annotations

import shutil
import subprocess
import tomllib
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

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    assert chart["appVersion"] == version
    assert values["image"]["repository"] == "ghcr.io/ilkerhalil/agent-registry"
    assert values["image"]["tag"] == version
    assert values["postgres"]["enabled"] is True


def test_templates_wire_the_admission_webhook():
    text = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted((CHART / "templates").glob("*.yaml"))
    )

    assert "kind: ValidatingWebhookConfiguration" in text
    assert "agent_registry.admission:app" in text
    assert "path: /validate" in text
    assert "failurePolicy: {{ .Values.admission.failurePolicy }}" in text
    assert 'resources: ["pods"]' in text
    assert 'args: ["init-db"]' in text
    assert "path: /readyz" in text
    assert "--ssl-certfile" in text
    assert "genSignedCert" in text
    assert "caBundle: {{ $caBundle | quote }}" in text
    assert "kind: StatefulSet" in text

    if shutil.which("helm"):
        rendered = subprocess.run(
            ["helm", "template", "docket", str(CHART)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert rendered.returncode == 0, rendered.stderr
        docs = [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]
        kinds = {(doc["kind"], doc["metadata"]["name"]) for doc in docs}
        assert ("Deployment", "docket-registry") in kinds
        assert ("Deployment", "docket-admission") in kinds
        assert ("Secret", "docket-admission-tls") in kinds
        assert ("StatefulSet", "docket-postgres") in kinds
        webhook = next(doc for doc in docs if doc["kind"] == "ValidatingWebhookConfiguration")
        assert webhook["webhooks"][0]["clientConfig"]["caBundle"]

        with_ingress = subprocess.run(
            ["helm", "template", "docket", str(CHART), "--set", "ingress.enabled=true"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert with_ingress.returncode == 0, with_ingress.stderr
        ingress_docs = [doc for doc in yaml.safe_load_all(with_ingress.stdout) if doc]
        assert any(
            doc["kind"] == "Ingress" and doc["metadata"]["name"] == "docket" for doc in ingress_docs
        )
