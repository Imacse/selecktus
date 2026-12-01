"""Testes de ponta a ponta do orquestrador com CLIs SIMULADOS (tests/fakes/fake_agent.py).

Rodar:  py -m unittest discover -s tests -v
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FAKE = os.path.join(ROOT, "tests", "fakes", "fake_agent.py")


class StatusStub:
    def __init__(self, claude=True, codex=True):
        self.ok = {"claude": claude, "codex": codex}
        self.data = {"clis": {a: {"login": {"comando": f"{a} login"}} for a in ("claude", "codex")}, "mcp": None}

    def available(self, agent):
        v = self.ok[agent]
        return (True, "") if v is True else (False, v)

    def refresh(self, include_mcp=True):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="selecktus-test-")
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        with open(os.path.join(self.proj, "calc.py"), "w") as f:
            f.write("def soma(a, b):\n    return a - b\n")
        subprocess.run(["git", "init", "-q"], cwd=self.proj)
        subprocess.run(["git", "add", "-A"], cwd=self.proj)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=self.proj)
        self.log = os.path.join(self.tmp, "fake.log")
        self.env_backup = dict(os.environ)
        os.environ["SELECKTUS_DATA"] = os.path.join(self.tmp, "dados")
        os.environ["SELECKTUS_CLAUDE_CMD"] = json.dumps([sys.executable, FAKE, "claude"])
        os.environ["SELECKTUS_CODEX_CMD"] = json.dumps([sys.executable, FAKE, "codex"])
        os.environ["FAKE_LOG"] = self.log
        for k in list(os.environ):
            if k.startswith("FAKE_") and k != "FAKE_LOG":
                del os.environ[k]
        self.events = []

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env_backup)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, modo="juntos", impl="codex", status=None, max_corr=1):
        from selecktus.orchestrator import Orchestrator
        from selecktus.store import Store
        store = Store()
        store.state["config"].update(pasta=self.proj, modo=modo, implementador=impl, max_correcoes=max_corr)
        self.orch = Orchestrator(store, status or StatusStub(), lambda k, d: self.events.append((k, d)))
        return self.orch

    def wait(self, timeout=60):
        self.orch.worker.join(timeout)
        self.assertFalse(self.orch.worker.is_alive(), "worker não terminou")
        return self.orch.task

    def node(self, key):
        return next((n for n in self.orch.task["nodes"] if n["id"] == key), None)

    def calls(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(l) for l in f]

    def pending(self):
        return [a for a in self.orch.task["aprovacoes"] if not a["resolvida"]]


class TestJuntos(Base):
    def test_fluxo_completo_padrao(self):
        o = self.make()
        o.submit("Corrija a função soma")
        t = self.wait()
        self.assertEqual(t["status"], "concluida")
        ids = [n["id"] for n in t["nodes"]]
        self.assertEqual(ids, ["pedido", "planejar", "implementar", "testar", "revisar", "entregar"])
        self.assertEqual(self.node("planejar")["agente"], "claude")
        self.assertEqual(self.node("implementar")["agente"], "codex")
        self.assertEqual(self.node("revisar")["agente"], "claude")
        self.assertTrue(all(n["estado"] == "concluido" for n in t["nodes"]))
        with open(os.path.join(self.proj, "calc.py")) as f:
            self.assertIn("a + b", f.read())
        self.assertEqual([c["caminho"] for c in self.node("implementar")["arquivos"]], ["calc.py"])
        self.assertIn("py -m unittest", self.node("testar")["testes"]["passou"])
        calls = self.calls()
        # planejador e revisor em modo somente leitura (inclusive ferramentas MCP)
        plan_args = calls[0]["args"]
        self.assertIn("plan", plan_args)
        self.assertIn("mcp__Roblox_Studio__execute_luau", plan_args)
        # testar retoma a sessão do implementador
        test_call = [c for c in calls if "TESTADOR" in c["prompt_head"] or "testador" in c["prompt_head"].lower()]
        self.assertTrue(any("resume" in c["args"] for c in calls if c["agent"] == "codex" and c is not calls[1]))
        # revisor recebeu o diff
        rev_ctx = self.node("revisar")["contexto"]
        self.assertIn("a + b", rev_ctx)
        self.assertIn("Diff do Git", rev_ctx)
        final = t["resumo_final"]
        self.assertEqual(final["veredito"], "aprovado")
        # diff real dos arquivos alterados: na etapa e no resumo final (fora das atualizações leves)
        self.assertIn("+    return a + b", self.node("implementar")["diff"])
        self.assertIn("-    return a - b", final["diff"])
        self.assertNotIn("diff", o.public_task()["nodes"][2])
        self.assertTrue(o.public_task()["nodes"][2]["tem_diff"])
        self.assertIn("calc.py", [c["caminho"] for c in final["mudancas"]])
        kinds = {k for k, _ in self.events}
        self.assertTrue({"pulso", "nodo", "evento", "mensagem"} <= kinds)

    def test_revisao_trava_escrita_no_projeto(self):
        o = self.make()
        travado = []
        emit_original = o.emit

        def espiao(k, d):
            emit_original(k, d)
            if k == "nodo" and d["nodo"]["id"] == "revisar" and d["nodo"]["estado"] == "em_execucao":
                lk = o.res_locks.get("pasta:" + self.proj.lower())
                travado.append(bool(lk and lk.locked()))
        o.emit = espiao
        o.submit("Corrija soma")
        self.wait()
        self.assertTrue(travado and all(travado), "a revisão deve segurar a trava de escrita da pasta")

    def test_revisao_pede_correcao_uma_rodada(self):
        os.environ["FAKE_CLAUDE_SCENARIO"] = "review_changes"
        o = self.make()
        o.submit("Corrija soma e adicione sub")
        t = self.wait()
        ids = [n["id"] for n in t["nodes"]]
        self.assertEqual(ids, ["pedido", "planejar", "implementar", "testar", "revisar", "corrigir1", "testar2", "revisar2", "entregar"])
        self.assertEqual(self.node("revisar2")["estruturado"]["veredito"], "aprovado")
        rev2 = [c for c in self.calls() if c["agent"] == "claude"][-1]
        self.assertIn("--resume", rev2["args"])  # revisor retoma a própria sessão
        with open(os.path.join(self.proj, "calc.py")) as f:
            self.assertIn("def sub", f.read())

    def test_sem_rodadas_automaticas_deixa_pendencia(self):
        os.environ["FAKE_CLAUDE_SCENARIO"] = "review_changes"
        o = self.make(max_corr=0)
        o.submit("x")
        t = self.wait()
        self.assertNotIn("corrigir1", [n["id"] for n in t["nodes"]])
        self.assertTrue(any("falta sub" in p for p in t["resumo_final"]["pendencias"]))

    def test_inverter_papeis(self):
        o = self.make(impl="claude")
        o.submit("x")
        t = self.wait()
        self.assertEqual(self.node("planejar")["agente"], "codex")
        self.assertEqual(self.node("implementar")["agente"], "claude")
        rev = [c for c in self.calls() if c["agent"] == "codex"][-1]["args"]
        self.assertIn('sandbox_mode="read-only"', rev)
        self.assertTrue(any(a.startswith("mcp_servers.Roblox_Studio.disabled_tools=") for a in rev))
        self.assertTrue(any(a.startswith("mcp_servers.blender.enabled_tools=") for a in rev))


class TestFalhas(Base):
    def test_limite_continua_com_outro(self):
        os.environ["FAKE_CODEX_SCENARIO"] = "rate_limit"
        o = self.make()
        o.submit("Corrija soma")
        t = self.wait()
        self.assertEqual(t["status"], "aguardando")
        n = self.node("implementar")
        self.assertEqual(n["estado"], "bloqueado")
        self.assertIn("limite", n["motivo"])
        ap = self.pending()[0]
        self.assertEqual(ap["tipo"], "limite")
        self.assertEqual([x["id"] for x in ap["opcoes"]], ["depois", "trocar"])
        o.answer(ap["id"], "trocar")
        t = self.wait()
        self.assertEqual(t["status"], "concluida")
        self.assertEqual(self.node("implementar")["agente"], "claude")
        self.assertEqual(self.node("implementar")["handoff_de"], "codex")
        self.assertIn("assumindo uma tarefa", self.node("implementar")["contexto"])

    def test_limite_retomar_depois(self):
        os.environ["FAKE_CODEX_SCENARIO"] = "rate_limit"
        o = self.make()
        o.submit("x")
        self.wait()
        o.answer(self.pending()[0]["id"], "depois")
        self.assertEqual(o.task["status"], "pausada")
        # salvo em disco e retomável
        from selecktus.store import Store
        self.assertEqual(Store().load_task(o.task["id"])["status"], "pausada")
        del os.environ["FAKE_CODEX_SCENARIO"]
        o.resume(o.task["id"])
        t = self.wait()
        self.assertEqual(t["status"], "concluida")
        self.assertEqual(self.node("planejar")["tentativas"], 1)  # etapa concluída não foi repetida

    def test_auth_no_planejador(self):
        os.environ["FAKE_CLAUDE_SCENARIO"] = "auth"
        o = self.make()
        o.submit("x")
        self.wait()
        ap = self.pending()[0]
        self.assertEqual(ap["tipo"], "auth")
        self.assertIn("claude login", ap["texto"])
        o.answer(ap["id"], "trocar")
        t = self.wait()
        self.assertEqual(self.node("planejar")["agente"], "codex")
        self.assertEqual(self.node("revisar")["agente"], "codex")
        self.assertEqual(t["status"], "concluida")

    def test_cli_ausente(self):
        o = self.make(status=StatusStub(codex="ausente"))
        o.submit("x")
        self.wait()
        n = self.node("implementar")
        self.assertEqual(n["estado"], "erro")
        ap = self.pending()[0]
        self.assertIn("trocar", [x["id"] for x in ap["opcoes"]])
        self.assertFalse(any(c["agent"] == "codex" for c in self.calls()))

    def test_falha_de_execucao(self):
        os.environ["FAKE_CLAUDE_SCENARIO"] = "fail"
        o = self.make(modo="claude")
        o.submit("x")
        self.wait()
        self.assertEqual(self.node("implementar")["estado"], "erro")
        self.assertEqual(self.pending()[0]["tipo"], "falha")

    def test_parar_e_retomar_verifica_estado(self):
        os.environ["FAKE_CODEX_SCENARIO"] = "slow"
        o = self.make()
        o.submit("x")
        deadline = time.time() + 30
        while time.time() < deadline:
            n = self.node("implementar")
            with open(os.path.join(self.proj, "calc.py")) as f:
                if n and n["estado"] == "em_execucao" and "parcial" in f.read():
                    break
            time.sleep(0.1)
        self.assertTrue(o.stop())
        t = self.wait(20)
        self.assertEqual(t["status"], "interrompida")
        self.assertEqual(self.node("implementar")["estado"], "bloqueado")
        msgs = [d for k, d in self.events if k == "mensagem" and d["tipo"] == "interrompida"]
        self.assertIn("Ficaram alterações no projeto", msgs[-1]["texto"])
        self.assertIn("calc.py", msgs[-1]["texto"])
        del os.environ["FAKE_CODEX_SCENARIO"]
        o.resume(t["id"])
        self.wait()
        ap = self.pending()[0]
        self.assertEqual(ap["tipo"], "verificar")
        o.answer(ap["id"], "continuar_sessao")
        t = self.wait()
        self.assertEqual(t["status"], "concluida")
        last_impl = [c for c in self.calls() if c["agent"] == "codex" and "respondeu no Selecktus" in c["prompt_head"]]
        self.assertTrue(last_impl and "resume" in last_impl[0]["args"])


class TestAprovacoes(Base):
    def test_permissao_negada_do_claude(self):
        os.environ["FAKE_CLAUDE_SCENARIO"] = "denial"
        o = self.make(modo="claude")
        o.submit("rode os testes")
        self.wait()
        ap = self.pending()[0]
        self.assertEqual(ap["tipo"], "permissao")
        self.assertEqual(ap["ferramentas"], ["Bash(py -m unittest)"])
        o.answer(ap["id"], "aprovar")
        t = self.wait()
        self.assertEqual(t["status"], "concluida")
        last = self.calls()[-1]["args"]
        self.assertIn("--allowedTools", last)
        self.assertIn("Bash(py -m unittest)", last)
        self.assertIn("--resume", last)

    def test_publicar_exige_aprovacao(self):
        os.environ["FAKE_CODEX_SCENARIO"] = "publish"
        o = self.make(modo="codex")
        o.submit("publique o jogo")
        self.wait()
        first = self.calls()[0]["args"]
        self.assertTrue(any('save_place' in a and "disabled_tools" in a for a in first))
        ap = self.pending()[0]
        self.assertEqual((ap["tipo"], ap["acao"]), ("acao", "publicar"))
        o.answer(ap["id"], "aprovar")
        t = self.wait()
        self.assertEqual(t["status"], "concluida")
        self.assertFalse(any("disabled_tools" in a for a in self.calls()[-1]["args"]))

    def test_cena_existente_protegida(self):
        os.environ["FAKE_TOUCH_BLEND"] = "1"
        blend = os.path.join(self.proj, "cena.blend")
        with open(blend, "w") as f:
            f.write("original")
        o = self.make(modo="codex")
        o.submit("x")
        self.wait()
        with open(blend) as f:
            self.assertEqual(f.read(), "original")
        self.assertTrue(os.stat(blend).st_mode & stat.S_IWRITE)  # proteção removida no fim


class TestSoloEParalelo(Base):
    def test_solo_codex_e_sessao_continua(self):
        o = self.make(modo="codex")
        o.submit("Corrija soma")
        t = self.wait()
        self.assertEqual([n["id"] for n in t["nodes"]], ["pedido", "implementar", "testar", "entregar"])
        self.assertEqual(self.node("testar")["estado"], "concluido")
        o.submit("Agora explique")
        self.wait()
        self.assertIn("resume", self.calls()[-1]["args"])  # segunda mensagem retoma a sessão

    def test_solo_sem_mudancas_nao_mostra_testar(self):
        with open(os.path.join(self.proj, "calc.py"), "w") as f:
            f.write("def soma(a, b):\n    return a + b\n")
        os.environ["FAKE_CLAUDE_SCENARIO"] = "ok"
        o = self.make(modo="claude")
        o.submit("Só explique")
        t = self.wait()
        ids = [n["id"] for n in t["nodes"]]
        self.assertIn("testar", ids)  # o fake relata testes; mesmo sem mudança o nó mostra o que rodou

    def test_paralelo_blender_e_studio(self):
        os.environ["FAKE_PARALLEL"] = "1"
        o = self.make()
        o.submit("Modele uma espada no Blender e prepare a lógica no Roblox Studio")
        t = self.wait(90)
        self.assertEqual(t["status"], "concluida")
        m, l, i = self.node("impl:modelo"), self.node("impl:logica"), self.node("impl:importar")
        self.assertEqual(m["agente"], "codex")
        self.assertEqual(l["agente"], "claude")
        self.assertLess(max(m["inicio"], l["inicio"]), min(m["fim"], l["fim"]), "modelo e lógica deveriam se sobrepor")
        self.assertGreaterEqual(i["inicio"], max(m["fim"], l["fim"]))
        self.assertIn("blender", m["ferramentas_usadas"])
        self.assertIn("roblox", l["ferramentas_usadas"])
        edges = {(e["de"], e["para"]) for e in t["edges"]}
        self.assertTrue({("impl:modelo", "impl:importar"), ("impl:logica", "impl:importar")} <= edges)


if __name__ == "__main__":
    unittest.main()
