"""Persistência em %APPDATA%\\Selecktus: configuração, histórico, sessões e progresso das tarefas."""
from __future__ import annotations

import json
import os
import re
import threading

from .util import redact


def _safe(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", key)


def data_dir() -> str:
    base = os.environ.get("SELECKTUS_DATA") or os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Selecktus")
    os.makedirs(os.path.join(base, "tarefas"), exist_ok=True)
    os.makedirs(os.path.join(base, "snapshots"), exist_ok=True)
    return base


DEFAULT_CONFIG = {
    "pasta": "",
    "modo": "juntos",            # juntos | claude | codex
    "implementador": "codex",    # no modo juntos; o revisor/planejador é o outro
    "max_correcoes": 1,
    "blender_no_claude": True,   # injeta o MCP do Blender no Claude via --mcp-config
    "modo_leve": False,          # cérebro com menos brilho, névoa, resolução e pulsos
}


class Store:
    def __init__(self):
        self.dir = data_dir()
        self._lock = threading.RLock()
        self.state = {"config": dict(DEFAULT_CONFIG), "mensagens": [], "sessoes": {}, "tarefas": []}
        p = os.path.join(self.dir, "estado.json")
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    loaded = json.load(f)
                self.state.update(loaded)
                self.state["config"] = {**DEFAULT_CONFIG, **loaded.get("config", {})}
            except (OSError, json.JSONDecodeError):
                pass

    # ---------------------------------------------------------- arquivo
    def _write(self, path: str, obj) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(redact(json.dumps(obj, ensure_ascii=False, indent=1)))
        os.replace(tmp, path)

    def save(self):
        with self._lock:
            self.state["mensagens"] = self.state["mensagens"][-500:]
            self._write(os.path.join(self.dir, "estado.json"), self.state)

    # ---------------------------------------------------------- tarefas
    def save_task(self, task: dict):
        with self._lock:
            self._write(os.path.join(self.dir, "tarefas", task["id"] + ".json"), task)
            if task["id"] not in self.state["tarefas"]:
                self.state["tarefas"].append(task["id"])
                self.save()

    def load_task(self, task_id: str) -> dict | None:
        p = os.path.join(self.dir, "tarefas", os.path.basename(task_id) + ".json")
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    def save_snapshot(self, key: str, snap: dict):
        with self._lock:
            self._write(os.path.join(self.dir, "snapshots", _safe(key) + ".json"), snap)

    def load_snapshot(self, key: str) -> dict | None:
        try:
            with open(os.path.join(self.dir, "snapshots", _safe(key) + ".json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    # ---------------------------------------------------------- sessões dos agentes por pasta
    def session(self, pasta: str, agent: str) -> str | None:
        return self.state["sessoes"].get(pasta.lower(), {}).get(agent)

    def set_session(self, pasta: str, agent: str, sid: str | None):
        with self._lock:
            self.state["sessoes"].setdefault(pasta.lower(), {})[agent] = sid
            self.save()
