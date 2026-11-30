"""Execução real de `claude -p` e `codex exec`, com eventos normalizados.

Flags verificadas no --help das versões instaladas (Claude Code 2.1.330, codex-cli 0.167):
  claude -p --output-format stream-json --verbose  -> JSONL com system/init, assistant, user, result
         --resume <id>                              -> retoma a sessão
         --permission-mode plan|acceptEdits|default -> mantém o modelo de permissões do Claude
         --allowedTools / --disallowedTools         -> aprovações pontuais e bloqueios
         --mcp-config <arquivo>                     -> servidores MCP extras (ex.: Blender)
  codex exec --json -s read-only|workspace-write -  -> JSONL thread.started, item.*, turn.*
  codex exec --json resume <id> -                   -> retoma a sessão (sandbox via -c sandbox_mode=...)
  -c mcp_servers.<srv>.disabled_tools=[...]         -> bloqueia ferramentas MCP de escrita
O prompt sempre vai por stdin; nunca é interpolado em linha de comando.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field

from .clis import find_cli, tool_of_server, blender_mcp_command
from .util import CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW, clean_env, kill_tree, redact

# Ferramentas MCP que alteram cena/jogo. Bloqueadas em etapas somente leitura.
ROBLOX_WRITE_TOOLS = ["execute_luau", "multi_edit", "insert_asset", "save_place", "open_cloud_invoke",
                      "generate_mesh", "generate_material", "generate_texture", "generate_scene",
                      "generate_procedural_model", "generate_avatar", "generate_animation", "auto_setup_avatar",
                      "upload_image", "store_image", "create_skill", "edit_skill", "segment_mesh", "submit_feedback"]
BLENDER_READ_TOOLS = ["get_scene_info", "get_object_info", "look", "get_addon_status", "get_viewport_screenshot"]
BLENDER_WRITE_TOOLS = ["execute_blender_code"]
# Ferramentas que publicam/salvam o jogo: exigem aprovação explícita mesmo em etapas de escrita.
ROBLOX_GUARDED_TOOLS = ["save_place", "open_cloud_invoke"]


@dataclass
class Policy:
    write: bool                      # etapa pode alterar arquivos/cenas
    approved_tools: list = field(default_factory=list)   # aprovações pontuais do usuário
    allow_publish: bool = False      # usuário aprovou publicar/salvar o jogo
    full_access: bool = False        # usuário aprovou sair do sandbox (Codex)
    servers: dict = field(default_factory=lambda: {"roblox": "Roblox_Studio", "blender": "blender"})
    inject_blender_for_claude: bool = False


@dataclass
class RunResult:
    status: str = "ok"               # ok | auth | rate_limit | missing | cancelled | failed
    text: str = ""
    session_id: str | None = None
    denials: list = field(default_factory=list)
    error: str = ""
    reset_at: str | None = None
    tools_used: set = field(default_factory=set)
    structured: dict | None = None
    returncode: int | None = None


_AUTH_RE = re.compile(r"authentication_failed|not logged in|please run /login|\b401\b|unauthori[sz]ed|invalid api key|"
                      r"invalid x-api-key|oauth token (?:has )?expired|codex login|token_expired|refresh token", re.I)
_RATE_RE = re.compile(r"rate[_ ]limit|usage limit|\b429\b|quota|limit reached|too many requests|hit your (?:usage )?limit|"
                      r"usage_limit_reached|resets? at", re.I)


def classify_error(text: str, hint: str | None = None) -> str:
    h = (hint or "").lower()
    if h in ("authentication_failed", "billing_error") or _AUTH_RE.search(text or ""):
        return "auth"
    if h == "rate_limit" or _RATE_RE.search(text or ""):
        return "rate_limit"
    return "failed"


_BLOCK_RE = re.compile(r"```selecktus\s*(\{.*?\})\s*```", re.S)


def extract_block(text: str) -> dict | None:
    found = _BLOCK_RE.findall(text or "")
    for raw in reversed(found):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            continue
    return None


def _toml_list(items):
    return "[" + ",".join(json.dumps(i) for i in items) + "]"


def build_argv(agent: str, policy: Policy, session_id: str | None, tmpdir: str) -> list[str] | None:
    base = find_cli(agent)
    if not base:
        return None
    rb, bl = policy.servers.get("roblox", "Roblox_Studio"), policy.servers.get("blender", "blender")
    if agent == "claude":
        argv = base + ["-p", "--output-format", "stream-json"]
        if session_id:
            argv += ["--resume", session_id]
        disallowed = []
        if not policy.write:
            disallowed += [f"mcp__{rb}__{t}" for t in ROBLOX_WRITE_TOOLS] + [f"mcp__{bl}__{t}" for t in BLENDER_WRITE_TOOLS]
        elif not policy.allow_publish:
            disallowed += [f"mcp__{rb}__{t}" for t in ROBLOX_GUARDED_TOOLS]
        if disallowed:
            argv += ["--disallowedTools", *disallowed]
        if policy.approved_tools:
            argv += ["--allowedTools", *policy.approved_tools]
        if policy.inject_blender_for_claude:
            cmd = blender_mcp_command()
            if cmd:
                path = os.path.join(tmpdir, "selecktus-mcp-blender.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"mcpServers": {bl: {"type": "stdio", **cmd}}}, f)
                argv += ["--mcp-config", path]
        argv += ["--permission-mode", "acceptEdits" if policy.write else "plan", "--verbose"]
        return argv
    # codex
    sandbox = "danger-full-access" if (policy.write and policy.full_access) else ("workspace-write" if policy.write else "read-only")
    argv = base + ["exec", "--json", "--skip-git-repo-check", "-c", f'sandbox_mode="{sandbox}"']
    if not policy.write:
        argv += ["-c", f"mcp_servers.{rb}.disabled_tools={_toml_list(ROBLOX_WRITE_TOOLS)}",
                 "-c", f"mcp_servers.{bl}.enabled_tools={_toml_list(BLENDER_READ_TOOLS)}"]
    elif not policy.allow_publish:
        argv += ["-c", f"mcp_servers.{rb}.disabled_tools={_toml_list(ROBLOX_GUARDED_TOOLS)}"]
    if session_id:
        argv += ["resume", session_id]
    argv += ["-"]
    return argv


class AgentRun:
    """Um processo de agente. on_event recebe dicts normalizados (já redigidos)."""

    def __init__(self, agent: str, prompt: str, cwd: str, policy: Policy, on_event, session_id: str | None = None):
        self.agent, self.prompt, self.cwd, self.policy = agent, prompt, cwd, policy
        self.on_event = on_event
        self.session_id = session_id
        self.result = RunResult(session_id=session_id)
        self.proc: subprocess.Popen | None = None
        self._cancelled = False
        self._texts: list[str] = []
        self._stderr: list[str] = []
        self._tmp = tempfile.mkdtemp(prefix="selecktus-")
        self._claude_tools: dict[str, dict] = {}

    # ------------------------------------------------------------ ciclo de vida
    def run(self) -> RunResult:
        argv = build_argv(self.agent, self.policy, self.session_id, self._tmp)
        if not argv:
            self.result.status, self.result.error = "missing", f"CLI do {self.agent} não encontrado."
            return self.result
        self._emit({"t": "start", "argv": [os.path.basename(argv[0])] + argv[1:], "cwd": self.cwd})
        try:
            self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         cwd=self.cwd, env=clean_env(),
                                         creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
        except FileNotFoundError:
            self.result.status, self.result.error = "missing", f"CLI do {self.agent} não encontrado."
            return self.result
        except OSError as e:
            self.result.status, self.result.error = "failed", str(e)
            return self.result
        if self._cancelled:
            self.cancel()
        err_t = threading.Thread(target=self._read_stderr, daemon=True)
        err_t.start()
        try:
            self.proc.stdin.write(self.prompt.encode("utf-8"))
            self.proc.stdin.close()
        except OSError:
            pass
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                self._emit({"t": "log", "text": redact(line)[:2000]})
                continue
            try:
                (self._feed_claude if self.agent == "claude" else self._feed_codex)(obj)
            except Exception as e:  # evento inesperado não derruba a etapa
                self._emit({"t": "log", "text": f"evento não reconhecido: {e}"})
        self.proc.wait()
        err_t.join(timeout=5)
        self.result.returncode = self.proc.returncode
        self._finish()
        return self.result

    def cancel(self):
        self._cancelled = True
        if self.proc and self.proc.poll() is None:
            kill_tree(self.proc.pid)

    def _read_stderr(self):
        for raw in self.proc.stderr:
            line = redact(raw.decode("utf-8", "replace").rstrip())
            if line:
                self._stderr.append(line)
                if len(self._stderr) > 200:
                    self._stderr = self._stderr[-200:]

    def _emit(self, ev: dict):
        ev["agente"] = self.agent
        self.on_event(ev)

    def _finish(self):
        r = self.result
        if not r.text:
            r.text = "\n\n".join(self._texts)
        r.structured = extract_block(r.text) or extract_block(chr(10).join(self._texts))
        if self._cancelled:
            r.status = "cancelled"
            return
        if r.status == "ok" and self.proc.returncode not in (0, None):
            blob = r.error or r.text or "\n".join(self._stderr[-20:])
            r.status = classify_error(blob)
            r.error = r.error or blob[-1500:]
        if r.status == "ok" and r.error:
            r.status = classify_error(r.error)
        if r.status != "ok" and not r.error:
            r.error = "\n".join(self._stderr[-20:])
        r.error = redact(r.error)

    # ------------------------------------------------------------ Claude
    def _feed_claude(self, d: dict):
        t = d.get("type")
        r = self.result
        if d.get("session_id"):
            if d["session_id"] != r.session_id:
                r.session_id = d["session_id"]
                self._emit({"t": "session", "id": r.session_id})
        if t == "system" and d.get("subtype") == "init":
            for s in d.get("mcp_servers") or []:
                self._emit({"t": "mcp", "server": s.get("name"), "status": s.get("status"),
                            "ferramenta": tool_of_server(s.get("name", ""))})
        elif t == "assistant":
            msg = d.get("message") or {}
            if d.get("error"):
                r.status = classify_error(json.dumps(msg.get("content")), d.get("error"))
                r.error = redact(" ".join(c.get("text", "") for c in msg.get("content", []) if isinstance(c, dict)))
            for c in msg.get("content") or []:
                if c.get("type") == "text" and c.get("text"):
                    txt = redact(c["text"])
                    self._texts.append(txt)
                    self._emit({"t": "text", "text": txt})
                elif c.get("type") == "tool_use":
                    name = c.get("name", "")
                    inp = c.get("input") or {}
                    self._claude_tools[c.get("id", "")] = {"name": name, "input": inp}
                    ev = {"t": "tool", "name": name, "detail": redact(json.dumps(inp, ensure_ascii=False))[:600]}
                    if name.startswith("mcp__"):
                        parts = name.split("__")
                        ev["server"] = parts[1] if len(parts) > 2 else ""
                        ev["ferramenta"] = tool_of_server(ev["server"])
                        if ev["ferramenta"]:
                            r.tools_used.add(ev["ferramenta"])
                    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit") and inp.get("file_path"):
                        self._emit({"t": "file", "path": inp["file_path"], "kind": "edit"})
                    if name in ("Bash", "PowerShell") and inp.get("command"):
                        ev["command"] = redact(inp["command"])[:600]
                    self._emit(ev)
        elif t == "user":
            for c in (d.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    info = self._claude_tools.get(c.get("tool_use_id", ""), {})
                    content = c.get("content")
                    if isinstance(content, list):
                        content = " ".join(x.get("text", "") for x in content if isinstance(x, dict))
                    self._emit({"t": "tool_end", "name": info.get("name", "?"), "ok": not c.get("is_error"),
                                "output": redact(str(content or ""))[:1500]})
        elif t == "rate_limit_event":
            info = d.get("rate_limit_info") or {}
            if info.get("status") == "rejected":
                r.status, r.reset_at = "rate_limit", str(info.get("resetsAt") or "")
                r.error = "Limite de uso do Claude atingido."
            self._emit({"t": "log", "text": f"limite: {info.get('status')}"})
        elif t == "result":
            r.text = redact(d.get("result") or "") or r.text
            r.denials = [{"tool": x.get("tool_name"), "input": redact(json.dumps(x.get("tool_input"), ensure_ascii=False))[:500]}
                         for x in d.get("permission_denials") or []]
            if d.get("is_error") or (d.get("subtype") or "").startswith("error"):
                if r.status == "ok":
                    r.status = classify_error(r.text + " " + str(d.get("subtype")), d.get("error"))
                r.error = r.error or r.text or str(d.get("subtype"))
            self._emit({"t": "usage", "custo_usd": d.get("total_cost_usd"), "turnos": d.get("num_turns")})

    # ------------------------------------------------------------ Codex
    def _feed_codex(self, d: dict):
        t = d.get("type")
        r = self.result
        if t == "thread.started":
            r.session_id = d.get("thread_id")
            self._emit({"t": "session", "id": r.session_id})
        elif t in ("item.started", "item.completed", "item.updated"):
            it = d.get("item") or {}
            kind = it.get("type")
            done = t == "item.completed"
            if kind == "agent_message" and done:
                txt = redact(it.get("text", ""))
                self._texts.append(txt)
                r.text = txt
                self._emit({"t": "text", "text": txt})
            elif kind == "command_execution":
                cmd = redact(it.get("command", ""))[:600]
                if not done:
                    self._emit({"t": "tool", "name": "comando", "command": cmd, "detail": cmd})
                else:
                    self._emit({"t": "tool_end", "name": "comando", "command": cmd, "ok": it.get("exit_code") == 0,
                                "exit_code": it.get("exit_code"), "output": redact(it.get("aggregated_output", ""))[-1500:]})
            elif kind == "file_change" and done:
                for ch in it.get("changes") or []:
                    self._emit({"t": "file", "path": ch.get("path"), "kind": ch.get("kind")})
            elif kind == "mcp_tool_call":
                server = it.get("server", "")
                ferramenta = tool_of_server(server)
                if ferramenta:
                    r.tools_used.add(ferramenta)
                name = f"{server}.{it.get('tool', '')}"
                if not done:
                    self._emit({"t": "tool", "name": name, "server": server, "ferramenta": ferramenta,
                                "detail": redact(json.dumps(it.get("arguments"), ensure_ascii=False))[:600]})
                else:
                    ok = it.get("status") not in ("failed", "error") and not it.get("error")
                    self._emit({"t": "tool_end", "name": name, "ok": ok, "ferramenta": ferramenta,
                                "output": redact(json.dumps(it.get("result") or it.get("error"), ensure_ascii=False))[:1500]})
            elif kind == "error":
                msg = redact(it.get("message", ""))
                self._emit({"t": "log", "text": "aviso: " + msg})
            elif kind == "reasoning" and done and it.get("text"):
                self._emit({"t": "thinking", "text": redact(it["text"])[:1500]})
        elif t == "turn.failed":
            msg = redact(((d.get("error") or {}).get("message")) or "turno falhou")
            r.status, r.error = classify_error(msg), msg
        elif t == "error":
            msg = redact(d.get("message", ""))
            # erros de reconexão transitórios aparecem como "error" e o turno continua
            if _RATE_RE.search(msg) or _AUTH_RE.search(msg):
                r.status, r.error = classify_error(msg), msg
            self._emit({"t": "log", "text": "erro: " + msg})
        elif t == "turn.completed":
            self._emit({"t": "usage", **(d.get("usage") or {})})
