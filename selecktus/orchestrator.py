"""Orquestrador: ordem de execução, passagem de contexto, grafo, aprovações, parada e retomada.

O fluxo é reentrante: cada etapa vira um nó persistido. Ao retomar, nós concluídos são reaproveitados e
nós de escrita interrompidos só são repetidos depois de conferir o estado do projeto.
"""
from __future__ import annotations

import json
import os
import re
import stat
import threading
import time

from . import projectstate as ps
from . import prompts as P
from .agents import AgentRun, Policy
from .clis import AGENT_LABEL, AGENTS
from .util import new_id, now, redact

TIPOS = ("pedido", "planejar", "implementar", "testar", "revisar", "corrigir", "entregar")
TITULO = {"pedido": "Pedido", "planejar": "Planejar", "implementar": "Implementar", "testar": "Testar",
          "revisar": "Revisar", "corrigir": "Corrigir", "entregar": "Entregar"}
SCENE_EXTS = (".blend", ".rbxl", ".rbxlx")
SANDBOX_RE = re.compile(r"sandbox|access is denied|acesso negado|permission denied|operation not permitted|EPERM|EACCES", re.I)


def bloqueio_de_sandbox(saida: str) -> bool:
    """Negação de acesso que provavelmente impediu o comando. Avisos (ex.: o Git sem acesso ao
    ~/.config/git/ignore fora do projeto) não contam: o comando seguiu normalmente."""
    for linha in (saida or "").splitlines():
        if SANDBOX_RE.search(linha) and not linha.strip().lower().startswith(("warning:", "aviso:", "hint:")):
            return True
    return False
TOOL_WORDS = {"roblox": re.compile(r"roblox|studio|luau|\bplace\b|respawn|humanoid", re.I),
              "blender": re.compile(r"blender|\.blend|modelo 3d|modele|modelar|mesh", re.I)}


class Paused(Exception):
    """A tarefa parou esperando o usuário (aprovação, limite, login) ou foi cancelada."""


def other(agent: str) -> str:
    return "claude" if agent == "codex" else "codex"


class Orchestrator:
    def __init__(self, store, status, emit):
        self.store, self.status, self.emit = store, status, emit
        self.lock = threading.RLock()
        self.task: dict | None = None
        self.worker: threading.Thread | None = None
        self.runs: dict[str, AgentRun] = {}
        self.cancel_flag = threading.Event()
        self.res_locks: dict[str, threading.Lock] = {}
        self._last_save = 0.0

    # ================================================================ API pública
    def busy(self) -> bool:
        return bool(self.worker and self.worker.is_alive())

    def submit(self, text: str) -> dict:
        cfg = self.store.state["config"]
        pasta = cfg.get("pasta")
        if not pasta or not os.path.isdir(pasta):
            raise ValueError("Escolha uma pasta de projeto válida antes de enviar.")
        if self.busy():
            raise ValueError("Já existe uma tarefa em execução. Use Parar ou aguarde.")
        modo = cfg.get("modo", "juntos")
        impl = cfg.get("implementador", "codex")
        papeis = ({"planejador": other(impl), "implementador": impl, "testador": impl, "revisor": other(impl)}
                  if modo == "juntos" else {"executor": modo})
        task = {"id": new_id("t"), "pedido": text, "pasta": pasta, "modo": modo, "papeis": papeis,
                "max_correcoes": int(cfg.get("max_correcoes", 1)), "status": "executando", "criada": now(),
                "nodes": [], "edges": [], "aprovacoes": [], "substituicoes": {}, "flags": {}, "resumo_final": None,
                "git": ps.is_git(pasta)}
        snap = ps.snapshot(pasta)
        self.store.save_snapshot(task["id"] + "-inicio", snap)
        self.message("voce", text, task["id"])
        self._add_node(task, "pedido", "pedido", "voce", estado="concluido", saida=text,
                       contexto=f"Pasta: {pasta}\nModo: {self._modo_label(task)}")
        self.task = task
        self._save(force=True)
        self.emit("task", self.public_task())
        self._start_worker()
        return task

    def stop(self):
        t = self.task
        if not t or not self.busy():
            return False
        self.cancel_flag.set()
        for run in list(self.runs.values()):
            run.cancel()
        return True

    def resume(self, task_id: str | None = None):
        if self.busy():
            raise ValueError("Já existe uma tarefa em execução.")
        t = self.task if (self.task and (not task_id or self.task["id"] == task_id)) else self.store.load_task(task_id or "")
        if not t:
            raise ValueError("Tarefa não encontrada.")
        if t["status"] == "concluida":
            raise ValueError("Esta tarefa já foi concluída.")
        self.task = t
        t["status"] = "executando"
        self.message("selecktus", "Retomando a partir do último ponto registrado…", t["id"], tipo="progresso")
        self._save(force=True)
        self.emit("task", self.public_task())
        self._start_worker()

    def answer(self, approval_id: str, choice: str):
        t = self.task
        if not t:
            raise ValueError("Nenhuma tarefa ativa.")
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=10)
        ap = next((a for a in t["aprovacoes"] if a["id"] == approval_id and not a.get("resolvida")), None)
        if not ap:
            raise ValueError("Aprovação não encontrada ou já respondida.")
        if choice not in [o["id"] for o in ap["opcoes"]]:
            raise ValueError("Opção inválida.")
        ap["resolvida"], ap["escolha"] = True, choice
        node = self._node(t, ap.get("nodo")) if ap.get("nodo") else None
        label = next(o["rotulo"] for o in ap["opcoes"] if o["id"] == choice)
        self.message("voce", f"{label}", t["id"], tipo="resposta")
        kind = ap["tipo"]
        resume_now = True
        if choice == "depois":
            t["status"] = "pausada"
            self.message("selecktus", "Progresso salvo. Use “Retomar” quando o limite liberar.", t["id"], tipo="progresso")
            resume_now = False
        elif choice == "trocar":
            ag = ap["agente"]
            t["substituicoes"][ag] = other(ag)
            if node:
                node["handoff_de"] = ag
                node["sessao"] = None
        elif choice == "encerrar":
            t["status"] = "interrompida"
            self._deliver_interrupted(t, "Encerrada pelo usuário após falha.")
            resume_now = False
        elif kind == "permissao" and choice == "aprovar" and node:
            node.setdefault("aprovadas", []).extend(ap.get("ferramentas", []))
            node["retomar_prompt"] = P.resume_after_approval("aprovou as permissões: " + ", ".join(ap.get("ferramentas", [])))
        elif kind == "sandbox" and choice == "aprovar" and node:
            node["acesso_total"] = True
            node["retomar_prompt"] = P.resume_after_approval("aprovou acesso total fora do sandbox para refazer os comandos bloqueados.")
        elif kind == "acao" and node:
            acao = ap.get("acao")
            if choice == "aprovar":
                if acao == "publicar":
                    t["flags"]["permitir_publicar"] = True
                else:
                    t["flags"]["permitir_sobrescrever_cena"] = True
                node["retomar_prompt"] = P.resume_after_approval(f"APROVOU a ação '{acao}' em '{ap.get('alvo')}'. Pode prosseguir.")
            else:
                node["retomar_prompt"] = P.resume_after_approval(f"NEGOU a ação '{acao}'. Termine sem ela e registre em pendencias.")
        elif kind in ("permissao", "sandbox") and choice == "negar" and node:
            node["estado"] = "concluido"
            node.setdefault("pendencias", []).append("Permissão negada pelo usuário: " + ap["texto"][:200])
        elif kind == "verificar" and node:
            if choice == "continuar_sessao":
                node["retomar_prompt"] = P.resume_after_approval("pediu para continuar de onde você parou; o projeto já tem alterações desta etapa")
                node["verificado"] = True
            elif choice == "refazer":
                node["sessao"] = None
                node["verificado"] = True
            elif choice == "aceitar":
                node["estado"] = "concluido"
                node["verificado"] = True
        elif kind in ("auth", "falha") and choice == "tentar":
            self.status.refresh(include_mcp=False)
            time.sleep(0.2)
        self._save(force=True)
        self.emit("task", self.public_task())
        if resume_now and t["status"] not in ("interrompida", "concluida"):
            t["status"] = "executando"
            self._start_worker()

    def public_task(self, t: dict | None = None) -> dict | None:
        t = t or self.task
        if not t:
            return None
        light = dict(t)
        light["nodes"] = [self._no_leve(n) for n in t["nodes"]]
        return light

    @staticmethod
    def _no_leve(n: dict) -> dict:
        # eventos e diff completos só vão ao abrir a etapa (/api/nodo), não a cada atualização
        return {k: v for k, v in n.items() if k not in ("eventos", "diff")} | {"n_eventos": len(n.get("eventos", [])), "tem_diff": bool(n.get("diff"))}

    def node_detail(self, node_id: str) -> dict | None:
        t = self.task
        return self._node(t, node_id) if t else None

    # ================================================================ worker
    def _start_worker(self):
        self.cancel_flag.clear()
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def _run(self):
        t = self.task
        try:
            if t["modo"] == "juntos":
                self._flow_juntos(t)
            else:
                self._flow_solo(t)
            t["status"] = "concluida"
        except Paused:
            if self.cancel_flag.is_set():
                t["status"] = "interrompida"
                self._deliver_interrupted(t, "Tarefa interrompida pelo botão Parar.")
            elif t["status"] == "executando":
                t["status"] = "aguardando"
        except Exception as e:  # erro inesperado do próprio app
            t["status"] = "erro"
            self.message("selecktus", "Erro interno do Selecktus: " + redact(str(e)), t["id"], tipo="erro")
        finally:
            self.runs.clear()
            self._save(force=True)
            self.emit("task", self.public_task())

    # ================================================================ fluxos
    def _flow_solo(self, t):
        agent = t["papeis"]["executor"]
        limit, tools = self._tool_context(t, agent)
        prev = self.store.session(t["pasta"], agent)
        node = self._step(t, "implementar", "implementar", agent, write=True, after=["pedido"],
                          prompt=P.solo(t["pedido"], P.tools_context(limit, tools)), resume_session=prev,
                          limitacoes=limit, keep_session=True)
        st = node.get("estruturado") or {}
        if node["arquivos"] or (st.get("testes") or {}).get("rodou"):
            tn = self._ensure_node(t, "testar", "testar", node["agente"], after=["implementar"])
            if tn["estado"] != "concluido":
                testes = st.get("testes") or {}
                tn.update(estado="concluido" if testes.get("rodou") else "pulado", testes=testes,
                          contexto="Relatado pelo agente na mesma execução da etapa Implementar.",
                          saida=json.dumps(testes, ensure_ascii=False, indent=1) if testes else "O agente não registrou testes.",
                          motivo="" if testes.get("rodou") else "nenhuma verificação registrada")
                self._node_changed(t, tn)
        self._deliver(t)

    def _flow_juntos(self, t):
        pap = t["papeis"]
        planner, impl, rev = pap["planejador"], pap["implementador"], pap["revisor"]
        limit, tools = self._tool_context(t, planner)
        plan = self._step(t, "planejar", "planejar", planner, write=False, after=["pedido"],
                          prompt=P.plan(t["pedido"], self._agent(t, impl), self._agent(t, rev), P.tools_context(limit, tools)),
                          limitacoes=limit)
        ps_ = plan.get("estruturado") or {}
        plano_txt = self._plan_text(plan)
        subs = [s for s in ps_.get("subtarefas") or [] if isinstance(s, dict) and s.get("id")]
        ferr = {s.get("ferramenta") for s in subs}
        if len(subs) >= 2 and len(ferr - {None}) >= 2:
            last = self._parallel(t, subs, plano_txt, impl, rev)
        else:
            limit, tools = self._tool_context(t, impl)
            self._step(t, "implementar", "implementar", impl, write=True, after=["planejar"],
                       prompt=P.implement(t["pedido"], plano_txt, "", P.tools_context(limit, tools)), limitacoes=limit,
                       fontes=["pedido"])
            last = ["implementar"]
        _, tool_names = self._tool_context(t, impl)
        self._step(t, "testar", "testar", impl, write=True, after=last, resume_from=last[-1],
                   prompt=P.test(t["pedido"], plano_txt, ps_.get("testes_sugeridos") or [], tool_names))
        rodada, tkey, ikey = 1, "testar", last[-1]
        rev_node = self._review(t, rev, plano_txt, rodada, after=["testar"], test_key=tkey, impl_key=ikey)
        while self._needs_fix(rev_node) and rodada <= t["max_correcoes"]:
            probs = [p for p in (rev_node.get("estruturado") or {}).get("problemas", []) if p.get("gravidade") in ("alta", "media")]
            ck = f"corrigir{rodada}"
            self._step(t, ck, "corrigir", impl, write=True, after=[rev_node["id"]], resume_from=ikey, prompt=P.fix(probs),
                       fontes=[ikey])
            tkey = f"testar{rodada + 1}"
            self._step(t, tkey, "testar", impl, write=True, after=[ck], resume_from=ck,
                       prompt=P.test(t["pedido"], plano_txt, ps_.get("testes_sugeridos") or [], tool_names) +
                       "\nFoque nas verificações afetadas pela correção.")
            ikey = ck
            rodada += 1
            rev_node = self._review(t, rev, plano_txt, rodada, after=[tkey], test_key=tkey, impl_key=ck,
                                    resume_from=rev_node["id"])
        if self._needs_fix(rev_node):
            rev_node.setdefault("pendencias", []).append("A revisão ainda aponta problemas e o limite de rodadas automáticas foi atingido.")
        self._deliver(t)

    def _review(self, t, rev, plano_txt, rodada, after, test_key, impl_key, resume_from=None):
        key = "revisar" if rodada == 1 else f"revisar{rodada}"
        existing = self._node(t, key)
        if existing and existing["estado"] in ("concluido", "pulado"):
            return existing
        impl_node = self._node(t, impl_key) or {}
        resumo = (impl_node.get("estruturado") or {}).get("resumo") or (impl_node.get("saida") or "")[:3000]
        testes = (self._node(t, test_key) or {}).get("testes") or {}
        diff = ps.git_diff(t["pasta"]) if t.get("git") else ""
        limit, tools = self._tool_context(t, rev)
        return self._step(t, key, "revisar", rev, write=False, after=after, resume_from=resume_from,
                          prompt=P.review(t["pedido"], plano_txt, resumo, diff, testes, P.tools_context(limit, tools), rodada),
                          limitacoes=limit, fontes=[impl_key, "planejar"])

    @staticmethod
    def _needs_fix(rev_node) -> bool:
        st = rev_node.get("estruturado") or {}
        probs = [p for p in st.get("problemas") or [] if isinstance(p, dict) and p.get("gravidade") in ("alta", "media")]
        return st.get("veredito") == "mudancas" and bool(probs)

    def _parallel(self, t, subs, plano_txt, impl, rev):
        """Subtarefas independentes em paralelo; um único escritor por recurso (pasta ou cena)."""
        ids = {s["id"] for s in subs}
        for s in subs:
            s["depende"] = [d for d in s.get("depende") or [] if d in ids]
            s["agente"] = s.get("agente") if s.get("agente") in AGENTS else (impl if s.get("ferramenta") != "roblox" or not any(
                x.get("ferramenta") == "blender" for x in subs) else rev)
            self._ensure_node(t, "impl:" + s["id"], "implementar", s["agente"],
                              after=["impl:" + d for d in s["depende"]] or ["planejar"], titulo="Implementar · " + s.get("titulo", s["id"]),
                              ferramenta=s.get("ferramenta"))
        self._save(force=True)
        self.emit("task", self.public_task())
        done, errors, running = set(), [], {}
        pending = []
        for s in subs:
            if self._node(t, "impl:" + s["id"])["estado"] in ("concluido", "pulado"):
                done.add(s["id"])
            else:
                pending.append(s)

        def work(s):
            try:
                limit, tools = self._tool_context(t, s["agente"], only=s.get("ferramenta"))
                self._step(t, "impl:" + s["id"], "implementar", s["agente"], write=True,
                           after=["impl:" + d for d in s["depende"]] or ["planejar"],
                           prompt=P.implement(t["pedido"], plano_txt, "(subtarefa paralela)", P.tools_context(limit, tools), s),
                           limitacoes=limit, resources=self._resources(t, s.get("ferramenta")))
                done.add(s["id"])
            except Paused as e:
                errors.append(e)

        while pending or running:
            if not errors and not self.cancel_flag.is_set():
                for s in list(pending):
                    if all(d in done for d in s["depende"]):
                        pending.remove(s)
                        th = threading.Thread(target=work, args=(s,), daemon=True)
                        running[s["id"]] = th
                        th.start()
            for k, th in list(running.items()):
                if not th.is_alive():
                    running.pop(k)
            if not running and (errors or self.cancel_flag.is_set()):
                raise errors[0] if errors else Paused()
            if not running and pending and not any(all(d in done for d in s["depende"]) for s in pending):
                raise Paused()  # dependência não pôde ser concluída
            time.sleep(0.2)
        deps = {d for s in subs for d in s["depende"]}
        return ["impl:" + s["id"] for s in subs if s["id"] not in deps]

    def _resources(self, t, ferramenta):
        if ferramenta == "roblox":
            return ["cena:roblox"]
        if ferramenta == "blender":
            return ["cena:blender", "pasta:" + t["pasta"].lower()]
        return ["pasta:" + t["pasta"].lower()]

    # ================================================================ etapa genérica
    def _step(self, t, key, tipo, agent, write, prompt, after, resume_from=None, resume_session=None,
              limitacoes=None, keep_session=False, resources=None, fontes=None):
        node = self._ensure_node(t, key, tipo, agent, after=after)
        if fontes:
            node["fontes"] = [f for f in fontes if f != key and self._node(t, f)]
        if node["estado"] in ("concluido", "pulado"):
            return node
        if self.cancel_flag.is_set():
            raise Paused()
        agent = self._agent(t, node.get("agente_original") or agent)
        node["agente"] = agent
        node["escrita"] = write
        if limitacoes:
            node["limitacoes"] = sorted(set(node.get("limitacoes", []) + limitacoes))
        # ---- verificação antes de repetir uma etapa de escrita interrompida
        if (write and node.get("snapshot_antes") and not node.get("verificado") and not node.get("retomar_prompt")
                and not node.get("handoff_de")):
            before = self.store.load_snapshot(node["snapshot_antes"]) or {}
            diff = ps.changed(before, ps.snapshot(t["pasta"]))
            if diff:
                self._block(t, node, "verificar", "Esta etapa foi interrompida e já alterou arquivos: "
                            + ", ".join(c["caminho"] for c in diff[:12]) + ". Como continuar?",
                            [("continuar_sessao", "Continuar a sessão do agente"), ("refazer", "Refazer a etapa do zero"),
                             ("aceitar", "Considerar a etapa concluída")])
            node["verificado"] = True
        if node["estado"] == "concluido":
            return node
        # ---- disponibilidade do agente
        ok, why = self.status.available(agent)
        if not ok:
            self._agent_unavailable(t, node, agent, why)
        # ---- contexto e sessão
        session = None
        run_prompt = prompt
        if node.get("retomar_prompt"):
            session = node.get("sessao")
            run_prompt = node.pop("retomar_prompt") if session else prompt + "\n\n" + node.pop("retomar_prompt")
        elif node.get("handoff_de"):
            run_prompt = P.handoff(t["pedido"], self._done_summary(t), [c["caminho"] for c in self._changes_since_start(t)],
                                   TITULO[tipo]) + "\n---\n" + prompt
        else:
            src = self._node(t, resume_from) if resume_from else None
            if src and src.get("agente") == agent and src.get("sessao"):
                session = src["sessao"]
            elif resume_session:
                session = resume_session
        node["contexto"] = run_prompt
        policy = Policy(write=write, approved_tools=node.get("aprovadas", []),
                        allow_publish=bool(t["flags"].get("permitir_publicar")),
                        full_access=bool(node.get("acesso_total")),
                        servers=self._server_names(),
                        inject_blender_for_claude=bool(self.store.state["config"].get("blender_no_claude", True)))
        # escrita exige a trava da pasta; a revisão (somente leitura) também a segura, para que nenhuma
        # correção ou outra escrita comece no mesmo projeto antes de a revisão terminar
        res_keys = sorted(resources or (["pasta:" + t["pasta"].lower()] if (write or tipo == "revisar") else []))
        locks = [self.res_locks.setdefault(k, threading.Lock()) for k in res_keys]
        node["estado"], node["motivo"] = "na_fila", ("aguardando escrita: " + ", ".join(res_keys)) if locks else ""
        self._node_changed(t, node)
        for lk in locks:
            lk.acquire()
        protected = []
        try:
            if self.cancel_flag.is_set():
                raise Paused()
            snap_key = f"{t['id']}-{key}-antes"
            if write and not node.get("snapshot_antes"):
                self.store.save_snapshot(snap_key, ps.snapshot(t["pasta"]))
                node["snapshot_antes"] = snap_key
            if write and not t["flags"].get("permitir_sobrescrever_cena"):
                protected = self._protect_scenes(t["pasta"])
            node.update(estado="em_execucao", motivo="", inicio=node.get("inicio") or now(), fim=None, verificado=False)
            node["tentativas"] = node.get("tentativas", 0) + 1
            self._node_changed(t, node)
            self._pulse(t, node, "contexto")
            run = AgentRun(agent, run_prompt, t["pasta"], policy, lambda ev: self._on_event(t, node, ev), session_id=session)
            self.runs[key] = run
            result = run.run()
        finally:
            self._unprotect(protected)
            self.runs.pop(key, None)
            for lk in reversed(locks):
                lk.release()
        node["fim"] = now()
        if result.session_id:
            node["sessao"] = result.session_id
            if keep_session:
                self.store.set_session(t["pasta"], agent, result.session_id)
        node["saida"] = result.text
        node["estruturado"] = result.structured
        node["ferramentas_usadas"] = sorted(result.tools_used)
        node["ferramenta_ativa"] = None
        if write:
            before = self.store.load_snapshot(node["snapshot_antes"]) or {}
            node["arquivos"] = ps.changed(before, ps.snapshot(t["pasta"]))
            node["diff"] = ps.diff_arquivos(t["pasta"], node["arquivos"]) if t.get("git") else ""
        st = result.structured or {}
        if isinstance(st.get("testes"), dict):
            node["testes"] = st["testes"]
        if st.get("pendencias"):
            node["pendencias"] = list(dict.fromkeys(node.get("pendencias", []) + [str(p) for p in st["pendencias"]]))
        self._handle_result(t, node, agent, result)
        node["estado"] = "concluido"
        self._node_changed(t, node)
        self._pulse(t, node, "resultado")
        self._progress(t, node)
        return node

    def _handle_result(self, t, node, agent, result):
        if result.status == "cancelled" or self.cancel_flag.is_set():
            node.update(estado="bloqueado", motivo="cancelado pelo usuário")
            self._node_changed(t, node)
            raise Paused()
        if result.status == "rate_limit":
            node.update(estado="bloqueado", motivo="limite de uso do " + AGENT_LABEL[agent])
            opts = [("depois", "Retomar depois")]
            if self.status.available(other(agent))[0]:
                opts.append(("trocar", f"Continuar com o {AGENT_LABEL[other(agent)]}"))
            self._block(t, node, "limite", f"O {AGENT_LABEL[agent]} atingiu o limite de uso"
                        + (f" (libera em {result.reset_at})" if result.reset_at else "") + ". O progresso foi salvo.", opts, agente=agent)
        if result.status == "auth":
            self._agent_unavailable(t, node, agent, "auth", detail=result.error)
        if result.status == "missing":
            self._agent_unavailable(t, node, agent, "ausente")
        if result.status == "failed":
            node.update(estado="erro", motivo="falha de execução")
            opts = [("tentar", "Tentar de novo")]
            if self.status.available(other(agent))[0]:
                opts.append(("trocar", f"Continuar com o {AGENT_LABEL[other(agent)]}"))
            opts.append(("encerrar", "Encerrar a tarefa"))
            self._block(t, node, "falha", f"Falha ao executar o {AGENT_LABEL[agent]}: " + (result.error or "")[-600:], opts, agente=agent)
        # ---- permissões que dependem do usuário
        if result.denials:
            specs = []
            for d in result.denials:
                tool = d.get("tool") or "?"
                try:
                    inp = json.loads(d.get("input") or "{}")
                except json.JSONDecodeError:
                    inp = {}
                specs.append(f"{tool}({inp['command']})" if tool in ("Bash", "PowerShell") and inp.get("command") else tool)
            specs = list(dict.fromkeys(specs))
            node.update(estado="bloqueado", motivo="aguardando aprovação de permissão")
            self._block(t, node, "permissao", f"O {AGENT_LABEL[agent]} precisa de permissão para: " + "; ".join(specs),
                        [("aprovar", "Aprovar e continuar"), ("negar", "Negar")], ferramentas=specs)
        if agent == "codex" and node.get("escrita") and not node.get("acesso_total"):
            blocked = [e for e in node.get("eventos", []) if e.get("t") == "tool_end" and e.get("ok") is False
                       and e.get("name") == "comando" and bloqueio_de_sandbox(e.get("output") or "")]
            if blocked and not node.get("sandbox_perguntado"):
                node["sandbox_perguntado"] = True
                node.update(estado="bloqueado", motivo="possível bloqueio do sandbox")
                self._block(t, node, "sandbox", "Comandos do Codex podem ter sido barrados pelo sandbox: "
                            + "; ".join((e.get("command") or "")[:120] for e in blocked[:3])
                            + ". Aprovar acesso total (sem sandbox) para refazer?", [("aprovar", "Aprovar acesso total"), ("negar", "Seguir sem")])
        st = result.structured or {}
        ap = st.get("aprovacao")
        if isinstance(ap, dict) and ap.get("acao"):
            acao = "publicar" if "public" in str(ap.get("acao")) else "sobrescrever_cena"
            flag = "permitir_publicar" if acao == "publicar" else "permitir_sobrescrever_cena"
            if not t["flags"].get(flag):
                node.update(estado="bloqueado", motivo="aguardando aprovação: " + acao)
                self._block(t, node, "acao", f"O {AGENT_LABEL[agent]} pede aprovação para "
                            + ("PUBLICAR o jogo" if acao == "publicar" else "SOBRESCREVER um arquivo de cena existente")
                            + f": {ap.get('alvo', '')}. Motivo: {ap.get('motivo', '')}", [("aprovar", "Aprovar"), ("negar", "Negar")],
                            acao=acao, alvo=ap.get("alvo"))
        scenes = ps.scene_files_touched(node.get("arquivos") or [])
        if scenes:
            node.setdefault("pendencias", []).append("Arquivos de cena alterados: " + ", ".join(scenes))

    def _agent_unavailable(self, t, node, agent, why, detail=""):
        nome = AGENT_LABEL[agent]
        o = other(agent)
        opts = []
        if why == "auth":
            node.update(estado="bloqueado", motivo=f"{nome} sem login")
            st = (self.status.data.get("clis") or {}).get(agent) or {}
            texto = (f"O {nome} não está autenticado. Conclua o login oficial: `{st.get('login', {}).get('comando', '')}` "
                     "(botão “Fazer login” no painel de status) e depois tente de novo.")
            opts.append(("tentar", "Já fiz login, tentar de novo"))
            kind = "auth"
        else:
            node.update(estado="erro", motivo=f"CLI do {nome} ausente")
            texto = f"O CLI do {nome} não foi encontrado nesta máquina."
            kind = "falha"
        if self.status.available(o)[0]:
            opts.append(("trocar", f"Continuar com o {AGENT_LABEL[o]}"))
        opts.append(("encerrar", "Encerrar a tarefa"))
        self._block(t, node, kind, texto, opts, agente=agent)

    def _block(self, t, node, kind, texto, opcoes, **extra):
        if node["estado"] not in ("bloqueado", "erro"):
            node["estado"] = "bloqueado"
        ap = {"id": new_id("a"), "tipo": kind, "texto": redact(texto), "nodo": node["id"], "resolvida": False,
              "opcoes": [{"id": i, "rotulo": r} for i, r in opcoes], "criada": now(), **extra}
        t["aprovacoes"].append(ap)
        self._node_changed(t, node)
        self.message("selecktus", ap["texto"], t["id"], tipo="aprovacao", aprovacao=ap["id"])
        self._save(force=True)
        raise Paused()

    # ================================================================ entrega
    def _deliver(self, t):
        last = [n["id"] for n in t["nodes"] if n["id"] != "entregar" and not any(e["de"] == n["id"] for e in t["edges"])]
        node = self._ensure_node(t, "entregar", "entregar", "selecktus", after=last or ["pedido"])
        node["estado"] = "em_execucao"
        self._node_changed(t, node)
        changes = self._changes_since_start(t)
        testes = {"rodou": [], "passou": [], "falhou": [], "nao_rodou": []}
        for n in t["nodes"]:
            for k in testes:
                testes[k] += (n.get("testes") or {}).get(k, []) if n["tipo"] == "testar" else []
        pend = []
        for n in t["nodes"]:
            pend += [f"[{TITULO[n['tipo']]}] {p}" for p in n.get("pendencias", [])]
            pend += [f"[{TITULO[n['tipo']]}] limitação: {lim}" for lim in n.get("limitacoes", [])]
            if n["tipo"] == "revisar":
                for p in (n.get("estruturado") or {}).get("problemas") or []:
                    if isinstance(p, dict) and n is self._last_of(t, "revisar") and (n.get("estruturado") or {}).get("veredito") == "mudancas":
                        pend.append(f"[Revisão] {p.get('gravidade', '')}: {p.get('descricao', '')}")
        resumo = {"mudancas": changes, "testes": testes, "pendencias": pend,
                  "diff": ps.diff_arquivos(t["pasta"], changes) if t.get("git") else "",
                  "diffstat": self._diffstat(t), "veredito": ((self._last_of(t, "revisar") or {}).get("estruturado") or {}).get("veredito")}
        t["resumo_final"] = resumo
        node.update(estado="concluido", saida=self._summary_text(t, resumo), arquivos=changes, testes=testes, fim=now(),
                    contexto="Resumo gerado pelo Selecktus a partir das etapas.")
        self._node_changed(t, node)
        self._pulse(t, node, "resultado")
        self.message("selecktus", node["saida"], t["id"], tipo="resultado")

    def _deliver_interrupted(self, t, motivo):
        changes = self._changes_since_start(t)
        feitos = [TITULO[n["tipo"]] + (f" ({AGENT_LABEL.get(n['agente'], n['agente'])})" if n["agente"] in AGENT_LABEL else "")
                  for n in t["nodes"] if n["estado"] == "concluido" and n["tipo"] != "pedido"]
        txt = motivo + "\n\nJá feito: " + (", ".join(feitos) if feitos else "nenhuma etapa concluída") + "."
        if changes:
            txt += "\n\n⚠ Ficaram alterações no projeto:\n" + "\n".join(f"• {c['tipo']}: {c['caminho']}" for c in changes[:40])
        else:
            txt += "\n\nNenhuma alteração ficou no projeto."
        txt += "\n\nUse “Retomar” para continuar do último ponto registrado."
        t["resumo_interrupcao"] = {"feitos": feitos, "mudancas": changes}
        self.message("selecktus", txt, t["id"], tipo="interrompida")

    def _summary_text(self, t, r):
        lines = ["Tarefa concluída."]
        if r["mudancas"]:
            lines.append("\nMudanças no projeto:")
            lines += [f"• {c['tipo']}: {c['caminho']}" for c in r["mudancas"][:40]]
        else:
            lines.append("\nNenhum arquivo do projeto foi alterado.")
        if r.get("diffstat"):
            lines.append("\n" + r["diffstat"])
        tt = r["testes"]
        if any(tt.values()):
            lines.append("\nTestes: rodou " + str(len(tt["rodou"])) + ", passou " + str(len(tt["passou"]))
                         + ", falhou " + str(len(tt["falhou"])) + ", não rodou " + str(len(tt["nao_rodou"])) + ".")
            for f in tt["falhou"]:
                lines.append(f"  ✗ {f}")
            for nr in tt["nao_rodou"]:
                lines.append("  – " + (f"{nr.get('item')}: {nr.get('motivo')}" if isinstance(nr, dict) else str(nr)))
        elif t["modo"] == "juntos" or r["mudancas"]:
            lines.append("\nNenhum teste foi registrado.")
        if r.get("veredito"):
            lines.append("\nRevisão: " + ("aprovada" if r["veredito"] == "aprovado" else "pede mudanças"))
        if r["pendencias"]:
            lines.append("\nPendências:")
            lines += [f"• {p}" for p in r["pendencias"]]
        final = self._last_agent_text(t)
        if final:
            lines.append("\nResposta do agente:\n" + final)
        return "\n".join(lines)

    def _last_agent_text(self, t):
        for n in reversed(t["nodes"]):
            if n["tipo"] in ("implementar", "corrigir") and n.get("saida"):
                return re.sub(r"```selecktus.*?```", "", n["saida"], flags=re.S).strip()[:4000]
        return ""

    def _diffstat(self, t):
        if not t.get("git"):
            return ""
        from .util import run_quick
        rc, out, _ = run_quick(["git", "diff", "--stat", "HEAD"], cwd=t["pasta"], timeout=30)
        return out.strip()[-2000:] if rc == 0 else ""

    # ================================================================ auxiliares
    def _agent(self, t, agent):
        seen = set()
        while agent in t.get("substituicoes", {}) and agent not in seen:
            seen.add(agent)
            agent = t["substituicoes"][agent]
        return agent

    def _modo_label(self, t):
        if t["modo"] == "juntos":
            p = t["papeis"]
            return f"Trabalhar juntos — {AGENT_LABEL[p['planejador']]} planeja e revisa, {AGENT_LABEL[p['implementador']]} implementa e testa"
        return "Só " + AGENT_LABEL[t["modo"]]

    def _plan_text(self, plan_node):
        st = plan_node.get("estruturado") or {}
        if st.get("plano"):
            txt = "\n".join(f"{i + 1}. {p}" for i, p in enumerate(st["plano"]))
            if st.get("criterios"):
                txt += "\nCritérios de aceitação:\n" + "\n".join(f"- {c}" for c in st["criterios"])
            return txt
        return re.sub(r"```selecktus.*?```", "", plan_node.get("saida") or "", flags=re.S).strip()[:4000]

    def _tool_context(self, t, agent, only=None):
        """Detecta ferramentas relevantes e registra limitações (app fechado, servidor MCP ausente)."""
        wanted = [k for k, rx in TOOL_WORDS.items() if rx.search(t["pedido"])] + self._folder_tools(t["pasta"])
        plan = self._node(t, "planejar")
        if plan:
            wanted += [f for f in (plan.get("estruturado") or {}).get("ferramentas") or [] if f in TOOL_WORDS]
        if only in TOOL_WORDS:
            wanted = [only]
        wanted = sorted(set(wanted))
        mcp = self.status.data.get("mcp") or {}
        limit, names = [], []
        for k in wanted:
            info = (mcp.get("ferramentas") or {}).get(k)
            if not info:
                limit.append(f"Status do {k} ainda não verificado.")
                continue
            names.append(info["nome"])
            acc = info["acesso"].get(agent) or {}
            if not acc.get("configurado"):
                limit.append(f"{info['nome']}: o {AGENT_LABEL[agent]} não tem servidor MCP configurado.")
            if not info["app_disponivel"]:
                limit.append(f"{info['nome']}: {info['detalhe']}")
        return limit, names

    @staticmethod
    def _folder_tools(pasta):
        found = []
        try:
            names = [n.lower() for n in os.listdir(pasta)]
        except OSError:
            return found
        if any(n.endswith((".rbxl", ".rbxlx")) or n in ("default.project.json", "aftman.toml", "rokit.toml") for n in names):
            found.append("roblox")
        if any(n.endswith(".blend") for n in names):
            found.append("blender")
        return found

    def _server_names(self):
        mcp = self.status.data.get("mcp") or {}
        out = {"roblox": "Roblox_Studio", "blender": "blender"}
        for k in out:
            for ag in AGENTS:
                srv = ((mcp.get("ferramentas") or {}).get(k, {}).get("acesso", {}).get(ag) or {}).get("servidor")
                if srv:
                    out[k] = srv
                    break
        return out

    def _protect_scenes(self, pasta):
        prot = []
        for root, dirs, names in os.walk(pasta):
            dirs[:] = [d for d in dirs if d not in ps.IGNORE_DIRS]
            for n in names:
                if n.lower().endswith(SCENE_EXTS):
                    full = os.path.join(root, n)
                    try:
                        mode = os.stat(full).st_mode
                        if mode & stat.S_IWRITE:
                            os.chmod(full, stat.S_IREAD)
                            prot.append(full)
                    except OSError:
                        pass
        return prot

    @staticmethod
    def _unprotect(files):
        for f in files:
            try:
                os.chmod(f, stat.S_IREAD | stat.S_IWRITE)
            except OSError:
                pass

    def _changes_since_start(self, t):
        before = self.store.load_snapshot(t["id"] + "-inicio") or {}
        return ps.changed(before, ps.snapshot(t["pasta"]))

    def _done_summary(self, t):
        out = []
        for n in t["nodes"]:
            if n["estado"] == "concluido" and n["tipo"] != "pedido":
                st = n.get("estruturado") or {}
                body = st.get("resumo") or (self._plan_text(n) if n["tipo"] == "planejar" else (n.get("saida") or "")[:1500])
                out.append(f"- {n.get('titulo')}: {body}")
        return "\n".join(out) or "(nenhuma)"

    def _node(self, t, node_id):
        return next((n for n in t["nodes"] if n["id"] == node_id), None) if t and node_id else None

    def _last_of(self, t, tipo):
        ns = [n for n in t["nodes"] if n["tipo"] == tipo]
        return ns[-1] if ns else None

    def _add_node(self, t, key, tipo, agent, **kw):
        n = {"id": key, "tipo": tipo, "titulo": kw.pop("titulo", None) or TITULO[tipo], "agente": agent,
             "estado": kw.pop("estado", "na_fila"), "motivo": "", "contexto": "", "saida": "", "eventos": [], "arquivos": [],
             "testes": None, "ferramentas_usadas": [], "ferramenta_ativa": None, "limitacoes": [], "pendencias": [],
             "sessao": None, "inicio": None, "fim": None, "agente_original": agent}
        n.update(kw)
        t["nodes"].append(n)
        return n

    def _ensure_node(self, t, key, tipo, agent, after, **kw):
        with self.lock:
            n = self._node(t, key)
            if not n:
                n = self._add_node(t, key, tipo, agent, **kw)
                for a in after:
                    if self._node(t, a) and not any(e["de"] == a and e["para"] == key for e in t["edges"]):
                        t["edges"].append({"de": a, "para": key})
                self._save(force=True)
                self.emit("task", self.public_task())
            return n

    def _on_event(self, t, node, ev):
        ev["ts"] = now()
        with self.lock:
            node["eventos"].append(ev)
            if len(node["eventos"]) > 400:
                node["eventos"] = node["eventos"][-400:]
            if ev["t"] == "session":
                node["sessao"] = ev["id"]
            if ev["t"] == "tool" and ev.get("ferramenta"):
                node["ferramenta_ativa"] = ev["ferramenta"]
                fu = set(node.get("ferramentas_usadas", []))
                fu.add(ev["ferramenta"])
                node["ferramentas_usadas"] = sorted(fu)
                self._node_changed(t, node, save=False)
            elif ev["t"] == "tool_end" and ev.get("ferramenta"):
                node["ferramenta_ativa"] = None
                self._node_changed(t, node, save=False)
        self.emit("evento", {"tarefa": t["id"], "nodo": node["id"], "ev": ev})
        self._save()

    def _node_changed(self, t, node, save=True):
        self.emit("nodo", {"tarefa": t["id"], "nodo": self._no_leve(node)})
        if save:
            self._save(force=True)

    def _pulse(self, t, node, kind):
        """Pulso visual: trabalho/contexto passando de uma etapa para outra (eventos reais do fluxo)."""
        if kind == "contexto":
            pares = [(e["de"], node["id"], False) for e in t["edges"] if e["para"] == node["id"]]
            ja = {p[0] for p in pares}
            pares += [(f, node["id"], True) for f in node.get("fontes", []) if f not in ja]
        else:
            pares = [(node["id"], e["para"], False) for e in t["edges"] if e["de"] == node["id"]]
        for de, para, extra in pares:
            a, b = self._node(t, de), self._node(t, para)
            self.emit("pulso", {"tarefa": t["id"], "de": de, "para": para, "tipo": kind, "fonte": extra,
                                "agente_de": (a or {}).get("agente"), "agente_para": (b or {}).get("agente")})

    def _progress(self, t, node):
        if node["tipo"] in ("entregar", "pedido"):
            return
        ag = AGENT_LABEL.get(node["agente"], node["agente"])
        st = node.get("estruturado") or {}
        extra = ""
        if node["tipo"] == "planejar" and st.get("plano"):
            extra = f" — {len(st['plano'])} passos, {len(st.get('criterios') or [])} critérios"
        elif node["tipo"] == "revisar" and st.get("veredito"):
            extra = " — " + ("aprovado" if st["veredito"] == "aprovado" else f"pede mudanças ({len(st.get('problemas') or [])} problemas)")
        elif node.get("arquivos"):
            extra = f" — {len(node['arquivos'])} arquivo(s) alterado(s)"
        self.message(node["agente"], f"{node['titulo']} concluído{extra}.", t["id"], tipo="progresso", nodo=node["id"])

    def message(self, de, texto, tarefa=None, tipo="texto", **extra):
        msg = {"id": new_id("m"), "de": de, "texto": redact(texto), "tarefa": tarefa, "tipo": tipo, "ts": now(), **extra}
        self.store.state["mensagens"].append(msg)
        self.store.save()
        self.emit("mensagem", msg)
        return msg

    def _save(self, force=False):
        t = self.task
        if not t:
            return
        if force or now() - self._last_save > 1.0:
            self._last_save = now()
            with self.lock:
                self.store.save_task(t)
