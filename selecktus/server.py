"""Servidor local (127.0.0.1) que serve a interface e a API. Exige token por sessão."""
from __future__ import annotations

import json
import mimetypes
import os
import queue
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import clis
from .clis import StatusCache
from .orchestrator import Orchestrator
from .store import Store
from .util import CREATE_NO_WINDOW, redact

from . import __version__


def _base_dir() -> str:
    if getattr(sys, "frozen", False):  # executável gerado pelo PyInstaller
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


WEB = os.path.join(_base_dir(), "web")


class Bus:
    def __init__(self):
        self.clients: list[queue.Queue] = []
        self.lock = threading.Lock()

    def emit(self, kind, data):
        payload = redact(json.dumps({"tipo": kind, "dados": data}, ensure_ascii=False, default=str))
        with self.lock:
            for q in list(self.clients):
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass

    def subscribe(self):
        q = queue.Queue(maxsize=5000)
        with self.lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)


class App:
    def __init__(self):
        self.token = secrets.token_urlsafe(24)
        self.bus = Bus()
        self.store = Store()
        self.status = StatusCache(on_update=lambda d: self.bus.emit("status", d))
        self.orch = Orchestrator(self.store, self.status, self.bus.emit)
        from .assistente import Assistente
        from .voz import Voz
        self.assistente = Assistente(self.store, self.orch, self.bus.emit)
        self.voz = Voz(self.bus.emit,
                       ao_comando=lambda texto, conf, original: self.assistente.tratar(texto, conf, "palavra", original),
                       ao_ditado=lambda texto, conf: self.assistente.tratar(texto, conf, "ditado"))
        self.voz_teste = os.environ.get("SELECKTUS_VOZ_TESTE") == "1"  # permite injetar WAV de teste
        last = self.store.state["tarefas"][-1:] if self.store.state["tarefas"] else []
        if last:
            t = self.store.load_task(last[0])
            if t:
                if t["status"] == "executando":  # o app foi fechado no meio da execução
                    t["status"] = "interrompida"
                    for n in t["nodes"]:
                        if n["estado"] in ("em_execucao", "na_fila") and n.get("inicio"):
                            n["estado"], n["motivo"] = "bloqueado", "o app foi fechado durante a etapa"
                self.orch.task = t
        self.status.refresh()

    def snapshot(self):
        return {"versao": __version__, "config": self.store.state["config"], "mensagens": self.store.state["mensagens"][-200:],
                "status": self.status.data, "tarefa": self.orch.public_task(), "ocupado": self.orch.busy(),
                "tarefas": self._task_list()}

    def _task_list(self):
        out = []
        for tid in self.store.state["tarefas"][-30:]:
            t = self.store.load_task(tid)
            if t:
                out.append({"id": t["id"], "pedido": t["pedido"][:120], "status": t["status"], "modo": t["modo"], "criada": t["criada"]})
        return list(reversed(out))

    # ------------------------------------------------------------------ ações
    def handle_voz(self, acao, body):
        cfg = self.store.state["config"]
        teste = str(body.get("teste") or "") if self.voz_teste else ""
        if teste and not os.path.isfile(teste):
            raise ValueError("Arquivo de teste não encontrado.")
        if acao == "estado":
            return {**self.voz.info(), "resposta_falada": bool(cfg.get("voz_resposta_falada")), "teste": self.voz_teste,
                    "apps": [a["nome"] for a in self.assistente.apps()]}
        if acao == "ditar":
            self.voz.ditar(teste or None)
            return {"ok": True}
        if acao == "palavra":
            self.voz.definir_palavra_chave(bool(body.get("ligar")), teste or None)
            return {"ok": True, "palavra_chave": self.voz.palavra_chave}
        if acao == "parar":
            self.voz.parar()
            return {"ok": True}
        if acao == "interromper":  # atalho global: fecha o microfone (inclusive a palavra-chave) e cancela ações
            self.voz.desligar()
            self.assistente.interromper()
            return {"ok": True}
        if acao == "desligar":
            self.voz.desligar()
            self.assistente.interromper()
            return {"ok": True}
        if acao == "responder":
            return self.assistente.responder(str(body.get("id")), str(body.get("escolha")))
        if acao == "resposta-falada":
            cfg["voz_resposta_falada"] = bool(body.get("ligar"))
            self.store.save()
            return {"ok": True}
        raise KeyError(acao)

    def handle(self, path, body):
        cfg = self.store.state["config"]
        if path == "/api/estado":
            return self.snapshot()
        if path == "/api/config":
            for k in ("modo", "implementador", "max_correcoes", "blender_no_claude", "modo_leve"):
                if k in body:
                    v = body[k]
                    if k == "modo" and v not in ("juntos", "claude", "codex"):
                        raise ValueError("Modo inválido.")
                    if k == "implementador" and v not in clis.AGENTS:
                        raise ValueError("Agente inválido.")
                    if k == "max_correcoes":
                        v = max(0, min(3, int(v)))
                    cfg[k] = v
            self.store.save()
            self.bus.emit("config", cfg)
            return cfg
        if path == "/api/pasta":
            bruto = str(body.get("pasta", "")).strip().strip('"')
            if not bruto or not os.path.isabs(os.path.expanduser(bruto)):
                # nunca resolve pasta vazia/relativa para a pasta atual do serviço
                raise ValueError("Informe o caminho completo da pasta do projeto.")
            p = os.path.abspath(os.path.expanduser(bruto))
            if not os.path.isdir(p):
                raise ValueError("Pasta não encontrada: " + p)
            cfg["pasta"] = p
            self.store.save()
            self.bus.emit("config", cfg)
            return cfg
        if path == "/api/escolher-pasta":
            p = pick_folder(cfg.get("pasta") or os.path.expanduser("~"))
            if p:
                cfg["pasta"] = p
                self.store.save()
                self.bus.emit("config", cfg)
            return cfg
        if path == "/api/enviar":
            text = str(body.get("texto", "")).strip()
            if not text:
                raise ValueError("Mensagem vazia.")
            return self.orch.public_task(self.orch.submit(text))
        if path == "/api/parar":
            return {"parado": self.orch.stop()}
        if path == "/api/retomar":
            self.orch.resume(body.get("tarefa"))
            return {"ok": True}
        if path == "/api/responder":
            self.orch.answer(str(body.get("aprovacao")), str(body.get("escolha")))
            return {"ok": True}
        if path == "/api/arvore":
            pasta = cfg.get("pasta") or ""
            if not pasta or not os.path.isdir(pasta):
                raise ValueError("Escolha uma pasta de projeto primeiro.")
            from .projectstate import tree
            return {"pasta": pasta, "arvore": tree(pasta)}
        if path.startswith("/api/voz/"):
            return self.handle_voz(path[len("/api/voz/"):], body)
        if path == "/api/nodo":
            return self.orch.node_detail(str(body.get("id")))
        if path == "/api/abrir-tarefa":
            if self.orch.busy():
                raise ValueError("Pare a tarefa atual antes de abrir outra.")
            t = self.store.load_task(str(body.get("id")))
            if not t:
                raise ValueError("Tarefa não encontrada.")
            self.orch.task = t
            self.bus.emit("task", self.orch.public_task())
            return self.orch.public_task()
        if path == "/api/status":
            self.status.refresh(include_mcp=bool(body.get("mcp", True)))
            return {"ok": True}
        if path == "/api/login":
            agent = body.get("agente")
            if agent not in clis.AGENTS:
                raise ValueError("Agente inválido.")
            return {"aberto": clis.open_login_terminal(agent)}
        if path == "/api/nova-conversa":
            if self.orch.busy():
                raise ValueError("Pare a tarefa atual primeiro.")
            self.store.state["mensagens"] = []
            self.store.state["sessoes"].pop((cfg.get("pasta") or "").lower(), None)
            self.store.save()
            self.orch.task = None
            return self.snapshot()
        raise KeyError(path)


def pick_folder(initial: str) -> str | None:
    """Seletor nativo de pasta num processo separado (não trava o servidor; funciona empacotado)."""
    import tempfile
    fd, out_path = tempfile.mkstemp(prefix="selecktus-pasta-", suffix=".txt")
    os.close(fd)
    if getattr(sys, "frozen", False):
        argv = [sys.executable, "--escolher-pasta", initial, out_path]
    else:
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            exe = exe[:-len("pythonw.exe")] + "python.exe"
        argv = [exe, "-m", "selecktus", "--escolher-pasta", initial, out_path]
    try:
        subprocess.run(argv, timeout=900, cwd=_base_dir(), creationflags=CREATE_NO_WINDOW)
        with open(out_path, encoding="utf-8") as f:
            out = f.read().strip()
    except Exception:
        return None
    finally:
        try:
            os.remove(out_path)
        except OSError:
            pass
    return os.path.abspath(out) if out and os.path.isdir(out) else None


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _auth(self, qs):
            tok = self.headers.get("X-Selecktus-Token") or (qs.get("t") or [""])[0]
            return secrets.compare_digest(tok, app.token)

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            if u.path == "/api/eventos":
                if not self._auth(qs):
                    return self._send(403, b'{"erro":"token"}')
                return self._sse()
            rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            full = os.path.abspath(os.path.join(WEB, rel))
            if not full.startswith(os.path.abspath(WEB)) or not os.path.isfile(full):
                return self._send(404, b"nao encontrado", "text/plain")
            with open(full, "rb") as f:
                data = f.read()
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, data, ctype, {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"})

        def do_POST(self):
            u = urlparse(self.path)
            if not self._auth(parse_qs(u.query)) or self.headers.get("Origin") not in (None, f"http://127.0.0.1:{self.server.server_port}"):
                return self._send(403, b'{"erro":"acesso negado"}')
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                res = app.handle(u.path, body)
                self._send(200, json.dumps(res, ensure_ascii=False, default=str).encode("utf-8"))
            except KeyError:
                self._send(404, b'{"erro":"rota"}')
            except ValueError as e:
                self._send(400, json.dumps({"erro": str(e)}, ensure_ascii=False).encode("utf-8"))
            except Exception as e:
                self._send(500, json.dumps({"erro": redact(f"{type(e).__name__}: {e}")}, ensure_ascii=False).encode("utf-8"))

        def _sse(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = app.bus.subscribe()
            try:
                self.wfile.write(b"retry: 1500\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(("data: " + msg + "\n\n").encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                app.bus.unsubscribe(q)

    return H


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # conexões fechadas pelo navegador (SSE, keep-alive) são normais; não poluir o log
        if isinstance(sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def serve(port: int = 0):
    app = App()
    httpd = _Server(("127.0.0.1", port), make_handler(app))
    httpd.daemon_threads = True
    return app, httpd
