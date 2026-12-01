"""Detecção dos CLIs (Claude Code e Codex), status de instalação/autenticação e MCP."""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import socket
import subprocess
import threading

from .util import CREATE_NO_WINDOW, clean_env, run_quick
import tempfile

# verificações de status rodam numa pasta neutra, nunca na pasta do app ou do projeto
PASTA_NEUTRA = tempfile.gettempdir()

AGENTS = ("claude", "codex")
AGENT_LABEL = {"claude": "Claude", "codex": "Codex"}


def _newest(paths):
    paths = [p for p in paths if os.path.isfile(p)]
    return max(paths, key=os.path.getmtime) if paths else None


def find_cli(agent: str) -> list[str] | None:
    """Retorna o argv base do CLI ou None. SELECKTUS_<AGENTE>_CMD (lista JSON) sobrescreve."""
    override = os.environ.get(f"SELECKTUS_{agent.upper()}_CMD")
    if override:
        try:
            v = json.loads(override)
            return v if isinstance(v, list) and v else None
        except json.JSONDecodeError:
            return None
    for name in (f"{agent}.exe", f"{agent}.cmd", agent):
        p = shutil.which(name)
        if p:
            return [p]
    la = os.environ.get("LOCALAPPDATA", "")
    ad = os.environ.get("APPDATA", "")
    home = os.path.expanduser("~")
    if agent == "claude":
        cands = [os.path.join(home, ".local", "bin", "claude.exe"), os.path.join(ad, "npm", "claude.cmd")]
        cands += glob.glob(os.path.join(la, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))
        cands += glob.glob(os.path.join(la, "AnthropicClaude", "*", "claude-code", "*", "claude.exe"))
    else:
        cands = [os.path.join(ad, "npm", "codex.cmd")]
        cands += glob.glob(os.path.join(la, "OpenAI", "Codex", "bin", "*", "codex.exe"))
    p = _newest(cands)
    return [p] if p else None


LOGIN_HELP = {
    "claude": {
        "comando": "claude auth login",
        "texto": "Abra um terminal e rode o login oficial do Claude Code. O navegador abre a página da Anthropic; "
                 "conclua lá. Alternativa: dentro de `claude`, digite /login. O Selecktus nunca lê nem guarda a credencial.",
    },
    "codex": {
        "comando": "codex login",
        "texto": "Abra um terminal e rode o login oficial do Codex (ChatGPT ou chave de API). "
                 "O Selecktus usa a sessão local que o Codex salvar.",
    },
}


INSTALL_HELP = {
    "claude": {
        "comando": "irm https://claude.ai/install.ps1 | iex",
        "url": "https://code.claude.com/docs/en/setup",
        "texto": "Instale o Claude Code pelo instalador oficial (PowerShell) ou veja a documentação. "
                 "Depois rode o login oficial e clique em “Verificar de novo”.",
    },
    "codex": {
        "comando": "npm install -g @openai/codex",
        "url": "https://developers.openai.com/codex/cli",
        "texto": "Instale o Codex CLI (requer Node.js) ou o app Codex para Windows, que traz o CLI. "
                 "Depois rode o login oficial e clique em “Verificar de novo”.",
    },
}


def cli_status(agent: str) -> dict:
    argv = find_cli(agent)
    st = {"agente": agent, "nome": AGENT_LABEL[agent], "instalado": False, "caminho": None, "versao": None,
          "autenticado": False, "metodo_auth": None, "detalhe": "", "login": LOGIN_HELP[agent],
          "instalar": INSTALL_HELP[agent]}
    if not argv:
        st["detalhe"] = f"CLI do {AGENT_LABEL[agent]} não encontrado no PATH nem nos locais padrão."
        return st
    rc, out, err = run_quick(argv + ["--version"], timeout=30, cwd=PASTA_NEUTRA)
    if rc != 0:
        st["detalhe"] = "O executável existe mas não respondeu a --version: " + (err or out)[:200]
        return st
    st.update(instalado=True, caminho=argv[-1] if len(argv) == 1 else " ".join(argv), versao=out.strip().splitlines()[0] if out.strip() else "?")
    if agent == "claude":
        rc, out, err = run_quick(argv + ["auth", "status"], timeout=30, cwd=PASTA_NEUTRA)
        try:
            d = json.loads(out)
            st["autenticado"] = bool(d.get("loggedIn"))
            st["metodo_auth"] = d.get("authMethod")
        except json.JSONDecodeError:
            st["detalhe"] = "Não foi possível ler `claude auth status`."
        if not st["autenticado"] and os.environ.get("ANTHROPIC_API_KEY"):
            st["autenticado"], st["metodo_auth"] = True, "ANTHROPIC_API_KEY"
    else:
        rc, out, err = run_quick(argv + ["login", "status"], timeout=30, cwd=PASTA_NEUTRA)
        text = (out + err).strip()
        st["autenticado"] = rc == 0 and "logged in" in text.lower() and "not logged" not in text.lower()
        st["metodo_auth"] = text.splitlines()[0] if st["autenticado"] and text else None
    if not st["autenticado"] and not st["detalhe"]:
        st["detalhe"] = "Instalado, mas sem login. " + LOGIN_HELP[agent]["texto"]
    return st


def open_login_terminal(agent: str) -> bool:
    """Abre um console novo rodando o comando oficial de login (o usuário conclui lá)."""
    argv = find_cli(agent)
    if not argv:
        return False
    sub = ["auth", "login"] if agent == "claude" else ["login"]
    # Console próprio, sem shell intermediário e sem argumentos vindos do usuário.
    subprocess.Popen(argv + sub, env=clean_env(), creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0)
    return True


# ---------------------------------------------------------------- MCP

TOOL_SERVERS = {
    "roblox": {"nome": "Roblox Studio", "padroes": ("roblox",)},
    "blender": {"nome": "Blender", "padroes": ("blender",)},
}


def tool_of_server(server: str) -> str | None:
    s = (server or "").lower()
    for key, info in TOOL_SERVERS.items():
        if any(p in s for p in info["padroes"]):
            return key
    return None


def _claude_mcp_list(argv) -> list[dict]:
    rc, out, err = run_quick(argv + ["mcp", "list"], timeout=90, cwd=PASTA_NEUTRA)
    servers = []
    for line in out.splitlines():
        m = re.match(r"^([\w.\-]+):\s+(.*?)\s+-\s+(.*)$", line.strip())
        if not m:
            continue
        status = m.group(3)
        ok = "connected" in status.lower() and "fail" not in status.lower()
        servers.append({"nome": m.group(1), "habilitado": True, "conectado": ok, "status": status.strip("√✓✗ ").strip()})
    return servers


def _codex_mcp_list(argv) -> list[dict]:
    rc, out, err = run_quick(argv + ["mcp", "list", "--json"], timeout=60, cwd=PASTA_NEUTRA)
    servers = []
    try:
        for s in json.loads(out):
            servers.append({"nome": s.get("name"), "habilitado": bool(s.get("enabled")), "conectado": None,
                            "status": "habilitado" if s.get("enabled") else ("desabilitado: " + str(s.get("disabled_reason") or ""))})
    except (json.JSONDecodeError, TypeError):
        pass
    return servers


def port_open(host: str, port: int, timeout=0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def process_running(names: tuple[str, ...]) -> bool:
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, creationflags=CREATE_NO_WINDOW,
                             timeout=15).stdout.decode("utf-8", "replace").lower()
    except Exception:
        return False
    # CSV: "nome.exe","pid",... — compara o nome exato (evita casar mcp-for-blender.exe com blender.exe)
    return any(f'"{n.lower()}"' in out for n in names)


def blender_mcp_command() -> dict | None:
    """Comando do servidor MCP do Blender (mesmo pacote que o Codex usa) para injetar no Claude via --mcp-config."""
    uvx = shutil.which("uvx")
    if not uvx:
        cand = glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages", "astral-sh.uv*", "uvx.exe"))
        uvx = cand[0] if cand else None
    if not uvx:
        return None
    return {"command": uvx, "args": ["mcp-for-blender"], "env": {"BLENDER_HOST": "localhost", "BLENDER_PORT": "9876"}}


def mcp_status() -> dict:
    res = {"clis": {}, "ferramentas": {}}
    for agent in AGENTS:
        argv = find_cli(agent)
        servers = (_claude_mcp_list(argv) if agent == "claude" else _codex_mcp_list(argv)) if argv else []
        res["clis"][agent] = servers
    blender_cmd = blender_mcp_command()
    studio_proc = process_running(("RobloxStudioBeta.exe", "RobloxStudio.exe"))
    blender_proc = process_running(("blender.exe",))
    blender_port = port_open("127.0.0.1", 9876)
    for key, info in TOOL_SERVERS.items():
        acessa = {}
        for agent in AGENTS:
            srv = [s for s in res["clis"][agent] if tool_of_server(s["nome"]) == key and s["habilitado"]]
            acessa[agent] = {"configurado": bool(srv), "servidor": srv[0]["nome"] if srv else None,
                             "via_selecktus": False}
            if key == "blender" and agent == "claude" and not srv and blender_cmd:
                acessa[agent].update(configurado=True, servidor="blender", via_selecktus=True)
        if key == "roblox":
            app_ok, detalhe = studio_proc, ("Roblox Studio aberto." if studio_proc else
                                            "Roblox Studio não está aberto. Abra o place e ative o MCP do Studio (Assistant > MCP).")
        else:
            app_ok = blender_port
            if blender_port:
                detalhe = "Add-on MCP do Blender ouvindo em localhost:9876."
            elif blender_proc:
                detalhe = "Blender aberto, mas o add-on MCP não está ouvindo na porta 9876 (N-panel > MCP > Connect)."
            else:
                detalhe = "Blender não está aberto. Abra o Blender 5.3 e conecte o add-on MCP (porta 9876)."
        res["ferramentas"][key] = {"nome": info["nome"], "app_disponivel": app_ok, "detalhe": detalhe, "acesso": acessa}
    return res


class StatusCache:
    """Atualiza o status em segundo plano (os health checks de MCP levam segundos)."""

    def __init__(self, on_update=None):
        self.data = {"clis": {}, "mcp": None, "atualizando": False}
        self.on_update = on_update
        self._lock = threading.Lock()

    def refresh(self, include_mcp=True):
        with self._lock:
            if self.data["atualizando"]:
                return
            self.data["atualizando"] = True

        def work():
            try:
                self.data["clis"] = {a: cli_status(a) for a in AGENTS}
                self._emit()
                if include_mcp:
                    self.data["mcp"] = mcp_status()
            finally:
                self.data["atualizando"] = False
                self._emit()

        threading.Thread(target=work, daemon=True).start()

    def _emit(self):
        if self.on_update:
            self.on_update(self.data)

    def available(self, agent: str) -> tuple[bool, str]:
        st = self.data["clis"].get(agent)
        if not st:
            return True, ""  # ainda não verificado: tenta e deixa o erro real classificar
        if not st["instalado"]:
            return False, "ausente"
        if not st["autenticado"]:
            return False, "auth"
        return True, ""
