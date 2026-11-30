"""Utilitários: redação de segredos, ambiente limpo, processos no Windows."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import uuid

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WIN else 0

# Padrões de credenciais que nunca podem aparecer em logs, na UI ou no disco.
_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-~+/=]{12,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(\"?(?:access_token|refresh_token|id_token|api[_-]?key|password|secret|token)\"?\s*[:=]\s*\"?)([^\s\",}]{6,})"),
]


def redact(text: str) -> str:
    if not text:
        return text
    out = text
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 2:
            out = pat.sub(lambda m: m.group(1) + "[REDIGIDO]", out)
        else:
            out = pat.sub("[REDIGIDO]", out)
    return out


# Variáveis que um host (ex.: o app Claude Desktop) injeta e que não devem
# vazar para os agentes filhos; as credenciais do próprio usuário ficam.
_HOST_ENV_PREFIXES = ("CLAUDE_CODE_", "CLAUDE_AGENT_SDK", "CLAUDE_PREVIEW")
_HOST_ENV_EXACT = {"CLAUDECODE", "CLAUDE_PID", "ANTHROPIC_BASE_URL"}


def clean_env(extra: dict | None = None) -> dict:
    env = {}
    for k, v in os.environ.items():
        if k in _HOST_ENV_EXACT or k.startswith(_HOST_ENV_PREFIXES):
            continue
        env[k] = v
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def run_quick(argv: list[str], timeout: float = 30, cwd: str | None = None, stdin: str | None = None):
    """Roda um comando curto sem shell. Retorna (rc, stdout, stderr) já redigidos."""
    try:
        p = subprocess.run(
            argv,
            input=(stdin.encode("utf-8") if stdin is not None else None),
            stdin=(None if stdin is not None else subprocess.DEVNULL),  # nunca herda o stdin do app desktop
            capture_output=True,
            timeout=timeout,
            cwd=cwd,
            env=clean_env(),
            creationflags=CREATE_NO_WINDOW,
        )
        return p.returncode, redact(p.stdout.decode("utf-8", "replace")), redact(p.stderr.decode("utf-8", "replace"))
    except FileNotFoundError:
        return 127, "", "não encontrado"
    except subprocess.TimeoutExpired:
        return 124, "", "tempo esgotado"
    except OSError as e:
        return 126, "", str(e)


def kill_tree(pid: int) -> None:
    """Encerra o processo e todos os filhos (shells que o agente abriu)."""
    if IS_WIN:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=CREATE_NO_WINDOW)
    else:  # pragma: no cover
        try:
            os.killpg(os.getpgid(pid), 9)
        except Exception:
            pass


def now() -> float:
    return time.time()


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:10]
