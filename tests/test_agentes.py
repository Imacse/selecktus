"""Parsers de eventos com linhas REAIS capturadas do codex-cli 0.167 e do Claude Code 2.1.330, e redação de segredos."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from selecktus.agents import AgentRun, Policy, build_argv, classify_error, extract_block  # noqa: E402
from selecktus.util import redact  # noqa: E402

CODEX_REAL = [
    {"type": "thread.started", "thread_id": "01a229dd-328f-7162-b653-71624f510e82"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "Vou ler `calc.py` para identificar o bug."}},
    {"type": "item.started", "item": {"id": "item_3", "type": "command_execution", "command": "powershell.exe -Command 'Get-Content -LiteralPath calc.py'", "aggregated_output": "", "exit_code": None, "status": "in_progress"}},
    {"type": "item.completed", "item": {"id": "item_3", "type": "command_execution", "command": "powershell.exe -Command 'Get-Content -LiteralPath calc.py'", "aggregated_output": "def soma(a, b):\r\n    return a - b\r\n", "exit_code": 0, "status": "completed"}},
    {"type": "item.completed", "item": {"id": "item_4", "type": "agent_message", "text": "Em `calc.py`, a função `soma` subtrai `b` de `a` em vez de somar."}},
    {"type": "turn.completed", "usage": {"input_tokens": 75589, "cached_input_tokens": 71424, "output_tokens": 264}},
]
CLAUDE_AUTH_REAL = [
    {"type": "system", "subtype": "init", "session_id": "d276675e-8b02-40e6-b35e-24359971e427", "mcp_servers": []},
    {"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "Not logged in · Please run /login"}]},
     "session_id": "d276675e-8b02-40e6-b35e-24359971e427", "error": "authentication_failed"},
    {"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login",
     "session_id": "d276675e-8b02-40e6-b35e-24359971e427", "permission_denials": []},
]


class FakeProc:
    returncode = 0

    def poll(self):
        return 0


def feed(agent, lines, rc=0):
    evs = []
    r = AgentRun(agent, "", ".", Policy(write=False), evs.append)
    for d in lines:
        (r._feed_claude if agent == "claude" else r._feed_codex)(d)
    r.proc = FakeProc()
    r.proc.returncode = rc
    r._finish()
    return r.result, evs


class TestParsers(unittest.TestCase):
    def test_codex_real(self):
        res, evs = feed("codex", CODEX_REAL)
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.session_id, "01a229dd-328f-7162-b653-71624f510e82")
        self.assertIn("subtrai", res.text)
        kinds = [e["t"] for e in evs]
        self.assertEqual(kinds, ["session", "text", "tool", "tool_end", "text", "usage"])

    def test_claude_auth_real(self):
        res, evs = feed("claude", CLAUDE_AUTH_REAL, rc=1)
        self.assertEqual(res.status, "auth")
        self.assertEqual(res.session_id, "d276675e-8b02-40e6-b35e-24359971e427")

    def test_classificacao(self):
        self.assertEqual(classify_error("You've hit your usage limit. Try again later."), "rate_limit")
        self.assertEqual(classify_error("Claude AI usage limit reached|1893456000"), "rate_limit")
        self.assertEqual(classify_error("unexpected status 401 Unauthorized"), "auth")
        self.assertEqual(classify_error("panic: segfault"), "failed")
        self.assertEqual(classify_error("x", "rate_limit"), "rate_limit")

    def test_codex_mcp_e_arquivos(self):
        res, evs = feed("codex", [
            {"type": "thread.started", "thread_id": "t1"},
            {"type": "item.started", "item": {"type": "mcp_tool_call", "server": "Roblox_Studio", "tool": "script_read", "status": "in_progress"}},
            {"type": "item.completed", "item": {"type": "mcp_tool_call", "server": "Roblox_Studio", "tool": "script_read", "status": "completed"}},
            {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "a.lua", "kind": "update"}]}},
            {"type": "turn.failed", "error": {"message": "stream error: 429 Too Many Requests"}},
        ], rc=1)
        self.assertEqual(res.status, "rate_limit")
        self.assertEqual(res.tools_used, {"roblox"})
        self.assertTrue(any(e["t"] == "file" and e["path"] == "a.lua" for e in evs))
        self.assertTrue(any(e.get("ferramenta") == "roblox" for e in evs))

    def test_bloco(self):
        self.assertEqual(extract_block('x\n```selecktus\n{"a": 1}\n```\ny\n```selecktus\n{"a": 2}\n```'), {"a": 2})
        self.assertIsNone(extract_block("sem bloco"))


class TestArgv(unittest.TestCase):
    def setUp(self):
        os.environ["SELECKTUS_CLAUDE_CMD"] = '["claude"]'
        os.environ["SELECKTUS_CODEX_CMD"] = '["codex"]'

    def tearDown(self):
        os.environ.pop("SELECKTUS_CLAUDE_CMD")
        os.environ.pop("SELECKTUS_CODEX_CMD")

    def test_prompt_nunca_no_argv(self):
        for ag in ("claude", "codex"):
            argv = build_argv(ag, Policy(write=True), None, ".")
            self.assertEqual(argv[-1] if ag == "codex" else "-p", "-" if ag == "codex" else "-p")
            self.assertNotIn("shell", " ".join(argv).lower())

    def test_claude_escrita(self):
        a = build_argv("claude", Policy(write=True), "sid", ".")
        self.assertEqual(a[a.index("--permission-mode") + 1], "acceptEdits")
        self.assertEqual(a[a.index("--resume") + 1], "sid")
        self.assertIn("mcp__Roblox_Studio__save_place", a)  # publicar exige aprovação
        self.assertNotIn("mcp__Roblox_Studio__execute_luau", a)

    def test_codex_resume(self):
        a = build_argv("codex", Policy(write=True, allow_publish=True), "tid", ".")
        self.assertEqual(a[-3:], ["resume", "tid", "-"])
        self.assertIn('sandbox_mode="workspace-write"', a)


class TestRedacao(unittest.TestCase):
    def test_segredos(self):
        s = 'sk-ant-api03-abcdefghijklmnopqrstuvwxyz e Bearer abcdefghijklmnop123 "access_token": "xyz123456789" ghp_abcdefghijklmnopqrstuvwxyz12'
        r = redact(s)
        for seg in ("abcdefghijklmnopqrstuvwxyz e", "abcdefghijklmnop123", "xyz123456789", "ghp_abc"):
            self.assertNotIn(seg, r)
        self.assertIn("[REDIGIDO]", r)
        self.assertEqual(redact("texto normal sem segredo"), "texto normal sem segredo")


if __name__ == "__main__":
    unittest.main()


class TestArvore(unittest.TestCase):
    def test_arvore_real_do_projeto(self):
        import shutil
        import tempfile
        from selecktus.projectstate import tree
        raiz = tempfile.mkdtemp(prefix="selecktus-arvore-")
        try:
            for d in ("src/components", "tests", "docs", ".git/objects", "node_modules/x"):
                os.makedirs(os.path.join(raiz, d))
            open(os.path.join(raiz, "src", "components", "app.py"), "w").close()
            open(os.path.join(raiz, "README.md"), "w").close()
            t = tree(raiz)
            self.assertEqual(t["caminho"], "")
            nomes = [f["nome"] for f in t["filhos"]]
            self.assertEqual(nomes, ["docs", "src", "tests", "README.md"])  # pastas primeiro; sem ocultas/dependências
            src = next(f for f in t["filhos"] if f["nome"] == "src")
            comp = src["filhos"][0]
            self.assertEqual((comp["caminho"], comp["filhos"][0]["caminho"]), ("src/components", "src/components/app.py"))
        finally:
            shutil.rmtree(raiz, ignore_errors=True)


class TestSandbox(unittest.TestCase):
    def test_aviso_do_git_nao_e_bloqueio(self):
        from selecktus.orchestrator import bloqueio_de_sandbox
        saida = "def soma(a, b):\nwarning: unable to access 'C:/Users/x/.config/git/ignore': Permission denied\n M calc.py"
        self.assertFalse(bloqueio_de_sandbox(saida))
        self.assertTrue(bloqueio_de_sandbox("npm ERR! Error: EPERM: operation not permitted, open 'C:/x'"))
        self.assertTrue(bloqueio_de_sandbox("Acesso negado."))


class TestPastaSegura(unittest.TestCase):
    def test_pasta_vazia_ou_relativa_e_recusada(self):
        import tempfile
        os.environ["SELECKTUS_DATA"] = tempfile.mkdtemp(prefix="selecktus-pasta-")
        try:
            from selecktus.clis import StatusCache
            from selecktus.server import App
            original = StatusCache.refresh
            StatusCache.refresh = lambda self, include_mcp=True: None  # sem verificar CLIs em segundo plano
            try:
                app = App()
            finally:
                StatusCache.refresh = original
            for ruim in ("", "   ", "relativa", "."):
                with self.assertRaises(ValueError):
                    app.handle("/api/pasta", {"pasta": ruim})
            self.assertEqual(app.store.state["config"]["pasta"], "")
        finally:
            os.environ.pop("SELECKTUS_DATA", None)
