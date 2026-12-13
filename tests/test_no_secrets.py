"""Critério eliminatório do edital: nenhuma chave de API em arquivo versionado.

Varre todos os arquivos rastreados pelo Git (ou, sem Git, todos os arquivos do projeto fora de
ambientes e caches) procurando formatos conhecidos de chave. Complementa o gitleaks, que
varre também o histórico (comando no README).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".omc", "index"}

_KEY_PATTERNS: dict[str, re.Pattern[str]] = {
    "Google/Gemini API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "OpenAI API key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36}"),
    "Chave privada": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    # Só na mesma linha: `GEMINI_API_KEY=` vazio (como no .env.example) é permitido
    "Atribuição de chave preenchida": re.compile(
        r"(?im)^[ \t]*(?:GEMINI|OPENAI|GOOGLE)_API_KEY[ \t]*=[ \t]*[^\s#]+"
    ),
}


def _tracked_files() -> list[Path]:
    git = shutil.which("git")
    if git and (ROOT / ".git").exists():
        out = subprocess.run(
            # Versionados + novos ainda não commitados que não estão no .gitignore
            [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8")
        return [ROOT / p for p in out.split("\0") if p]
    return [
        p for p in ROOT.rglob("*") if p.is_file() and not (_SKIP_DIRS & set(p.relative_to(ROOT).parts))
    ]


def test_nenhuma_chave_de_api_em_arquivo_versionado() -> None:
    achados: list[str] = []
    for path in _tracked_files():
        if not path.exists() or path.suffix in {".npy", ".png", ".jpg", ".pdf", ".zip"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for nome, pattern in _KEY_PATTERNS.items():
            if pattern.search(text):
                # Nunca imprime o valor encontrado, só o arquivo e o tipo
                achados.append(f"{path.relative_to(ROOT)}: {nome}")
    assert achados == [], "Possível segredo versionado: " + "; ".join(achados)
