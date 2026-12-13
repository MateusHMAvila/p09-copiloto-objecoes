"""Testes de API FastAPI e auditoria de higiene de segurança (zero segredos / dados reais)."""

from __future__ import annotations

import json
import re

from fastapi.testclient import TestClient

from copiloto.api.app import create_app
from copiloto.config import Settings

_SECRET_PATTERN = re.compile(r"(AIza[0-9A-Za-z\-_]{25,}|sk-[0-9A-Za-z\-_]{20,})")
_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def test_api_serves_frontend_and_documents_endpoint() -> None:
    settings = Settings()
    app = create_app(settings)
    client = TestClient(app)

    res_home = client.get("/")
    assert res_home.status_code == 200
    assert "Copiloto de Objeções" in res_home.text

    res_docs = client.get("/api/v1/documentos")
    assert res_docs.status_code == 200
    payload = res_docs.json()
    assert payload["total_arquivos"] == 10
    assert len(payload["vigentes"]) == 9
    assert len(payload["descartados"]) == 1
    assert payload["descartados"][0]["id"] == "ARG-2024"


def test_golden_report_endpoint_serves_both_evaluation_sets() -> None:
    client = TestClient(create_app(Settings()))

    golden = client.get("/api/v1/golden-report").json()
    assert golden["available"] is True
    assert golden["conjunto"] == "golden"
    assert golden["summary"]["dataset"] == "golden_set.json"

    inedito = client.get("/api/v1/golden-report", params={"set": "inedito"}).json()
    assert inedito["available"] is True
    assert inedito["conjunto"] == "inedito"
    assert inedito["summary"]["dataset"] == "holdout_set.json"
    assert {c["id"] for c in inedito["cases"]} == {f"H{i:02d}" for i in range(1, 13)}

    assert client.get("/api/v1/golden-report", params={"set": "../.env"}).status_code == 422


def test_golden_set_meets_minimum_edital_criteria() -> None:
    settings = Settings()
    cases = json.loads(settings.golden_set_path.read_text(encoding="utf-8"))
    assert len(cases) >= 15
    cats = [c["categoria"] for c in cases]
    assert sum(1 for c in cats if "adversarial" in c) >= 4
    assert sum(1 for c in cats if c == "ambiguo") >= 2
    assert sum(1 for c in cats if c == "fora_da_base") >= 2


def test_security_hygiene_no_secrets_and_only_fictional_emails() -> None:
    root = Settings().project_root
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore

    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert not _SECRET_PATTERN.search(env_example), ".env.example não pode conter chave real!"

    # Verifica que nenhum arquivo versionável em src/, data/, docs/ ou tests/ contém chaves reais
    for folder in ("src", "data", "tests", "web"):
        base = root / folder
        if not base.exists():
            continue
        for file_path in base.rglob("*"):
            if not file_path.is_file() or file_path.suffix not in {".py", ".md", ".json", ".html", ".css", ".js"}:
                continue
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            assert not _SECRET_PATTERN.search(content), f"Possível segredo encontrado em {file_path}"

    # Verifica que todo e-mail em data/ usa exclusivamente o domínio fictício `.exemplo`
    for md_path in (root / "data").rglob("*.md"):
        content = md_path.read_text(encoding="utf-8")
        for email in _EMAIL_PATTERN.findall(content):
            assert email.endswith(".exemplo"), f"E-mail não fictício detectado: {email} em {md_path.name}"
