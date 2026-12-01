"use strict";
// Selecktus — interface. Todo texto vindo dos agentes entra via textContent (sem HTML injetado).

const params = new URLSearchParams(location.search);
const TOKEN = params.get("t") || sessionStorage.getItem("selecktus-token") || "";
sessionStorage.setItem("selecktus-token", TOKEN);
if (params.get("t")) history.replaceState(null, "", "/");

const S = { config: {}, status: {}, tarefa: null, mensagens: [], sel: null, detalhe: null, tarefas: [] };
const NOME = { claude: "Claude", codex: "Codex", voce: "Você", selecktus: "Selecktus" };
const ESTADO = { na_fila: "na fila", em_execucao: "em execução", concluido: "concluído", bloqueado: "bloqueado", erro: "erro", pulado: "pulado" };
const COR = { na_fila: "#6b7796", em_execucao: "#45b6ff", concluido: "#3ddc84", bloqueado: "#ffc145", erro: "#ff5d6c", pulado: "#3a4561" };
const COR_AG = { claude: "#ff9a5a", codex: "#3ee0b0", voce: "#9fb3ff", selecktus: "#c08bff" };
const ICONE = { pedido: "✎", planejar: "☰", implementar: "⚒", testar: "⚗", revisar: "◉", corrigir: "↻", entregar: "➤" };
const FERR = { roblox: "Roblox Studio", blender: "Blender" };
const TSTATUS = { executando: "em execução", aguardando: "aguardando você", pausada: "pausada", interrompida: "interrompida", concluida: "concluída", erro: "erro" };

const $ = (s) => document.querySelector(s);
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null) e.append(c.nodeType ? c : document.createTextNode(String(c)));
  return e;
}
const SVGNS = "http://www.w3.org/2000/svg";
function sv(tag, attrs = {}, ...kids) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) { if (k === "text") e.textContent = v; else e.setAttribute(k, v); }
  for (const c of kids.flat()) if (c) e.append(c);
  return e;
}
const hora = (ts) => new Date(ts * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

async function api(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Selecktus-Token": TOKEN }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.erro || "Erro " + r.status); throw new Error(d.erro); }
  return d;
}
function toast(t) { const e = $("#toast"); e.textContent = t; e.hidden = false; clearTimeout(e._t); e._t = setTimeout(() => (e.hidden = true), 5000); }

// ------------------------------------------------------------------ topo
let pastaDoMapa = null;
function renderTopo() {
  const c = S.config;
  if (pastaDoMapa !== null && c.pasta !== pastaDoMapa) Cerebro.recarregar();
  pastaDoMapa = c.pasta || "";
  if (document.activeElement !== $("#pasta")) $("#pasta").value = c.pasta || "";
  document.querySelectorAll(".modos button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.modo === c.modo)));
  $("#papeis").style.display = c.modo === "juntos" ? "flex" : "none";
  const impl = c.implementador || "codex", plan = impl === "codex" ? "claude" : "codex";
  $("#papel-impl").textContent = NOME[impl]; $("#papel-impl").className = impl;
  $("#papel-plan").textContent = NOME[plan]; $("#papel-plan").className = plan;
  $("#max-corr").value = String(c.max_correcoes ?? 1);
}
function renderPills() {
  const box = $("#status-pills"); box.replaceChildren();
  const clis = S.status.clis || {};
  for (const a of ["claude", "codex"]) {
    const st = clis[a];
    let cls = "", txt = NOME[a] + ": verificando…";
    if (st) {
      if (!st.instalado) { cls = "er"; txt = NOME[a] + ": não instalado"; }
      else if (!st.autenticado) { cls = "av"; txt = NOME[a] + ": instalado · sem login"; }
      else { cls = "ok"; txt = NOME[a] + ": instalado · logado"; }
    }
    box.append(el("span", { class: "pill", title: st ? st.detalhe || st.versao : "" }, el("i", { class: cls }), txt));
  }
  const fer = (S.status.mcp || {}).ferramentas || {};
  for (const k of ["roblox", "blender"]) {
    const f = fer[k];
    const cls = !f ? "" : f.app_disponivel ? "ok" : "av";
    box.append(el("span", { class: "pill", title: f ? f.detalhe : "verificando MCP…" }, el("i", { class: cls }), FERR[k] + (f ? (f.app_disponivel ? " · conectado" : " · indisponível") : " · …")));
  }
  if ($("#gaveta").hidden === false) renderGaveta();
}
function renderGaveta() {
  const box = $("#status-detalhe"); box.replaceChildren();
  const clis = S.status.clis || {};
  for (const a of ["claude", "codex"]) {
    const st = clis[a] || {};
    const login = st.login || {};
    box.append(el("div", { class: "cartao" },
      el("h3", { text: NOME[a] + (a === "claude" ? " Code" : "") }),
      linha("Instalação", st.instalado ? "instalado" : "não encontrado", st.instalado ? "ok" : "ruim"),
      linha("Versão", st.versao || "—"),
      linha("Executável", st.caminho || "—"),
      linha("Autenticação", st.autenticado ? "logado" + (st.metodo_auth ? " (" + st.metodo_auth + ")" : "") : "sem login", st.autenticado ? "ok" : "av"),
      st.detalhe ? el("p", { class: "dica", text: st.detalhe }) : null,
      st.versao !== undefined && !st.instalado && st.instalar ? el("div", {},
        el("p", { text: st.instalar.texto }),
        el("p", {}, "Instalação oficial (PowerShell): ", el("code", { text: st.instalar.comando })),
        el("p", {}, el("a", { href: st.instalar.url, target: "_blank", rel: "noopener", text: "Documentação oficial: " + st.instalar.url })),
        el("p", { class: "dica" }, "Login depois de instalar: ", el("code", { text: login.comando || "" }))) : null,
      st.instalado && !st.autenticado ? el("div", {},
        el("p", {}, "Fluxo oficial: ", el("code", { text: login.comando || "" })),
        el("button", { onclick: () => api("/api/login", { agente: a }).then((r) => toast(r.aberto ? "Terminal de login aberto. Conclua lá e clique em Verificar de novo." : "Não consegui abrir o terminal.")) }, "Fazer login (abre o terminal)")) : null));
  }
  const mcp = S.status.mcp;
  const c = el("div", { class: "cartao" }, el("h3", { text: "Ferramentas via MCP" }));
  if (!mcp) c.append(el("p", { class: "dica", text: S.status.atualizando ? "Verificando servidores MCP (leva alguns segundos)…" : "Ainda não verificado." }));
  else {
    for (const k of ["roblox", "blender"]) {
      const f = mcp.ferramentas[k];
      c.append(el("h4", { text: f.nome }), linha("Aplicativo", f.app_disponivel ? "disponível" : "indisponível", f.app_disponivel ? "ok" : "av"),
        el("p", { class: "dica", text: f.detalhe }));
      for (const a of ["claude", "codex"]) {
        const ac = f.acesso[a];
        c.append(linha(NOME[a] + " acessa?", ac.configurado ? `sim — servidor “${ac.servidor}”` + (ac.via_selecktus ? " (injetado pelo Selecktus via --mcp-config)" : "") : "não configurado", ac.configurado ? "ok" : "av"));
      }
    }
    for (const a of ["claude", "codex"]) {
      const t = el("table", { class: "mcp" }, el("tr", {}, el("th", { text: "Servidor (" + NOME[a] + ")" }), el("th", { text: "Status" })));
      for (const s of mcp.clis[a] || []) t.append(el("tr", {}, el("td", { text: s.nome }), el("td", { text: s.status })));
      c.append(el("h4", { text: "Servidores MCP vistos pelo " + NOME[a] }), t);
    }
  }
  box.append(c);
}
function primeiroUso() {
  const c = S.status.clis || {};
  if (!c.claude || !c.codex || sessionStorage.getItem("selecktus-guia")) return;
  if (["claude", "codex"].some((a) => !c[a].instalado || !c[a].autenticado)) {
    sessionStorage.setItem("selecktus-guia", "1");
    $("#gaveta").hidden = false; renderGaveta();
  }
}
function linha(a, b, cls) { return el("div", { class: "linha" }, el("span", { text: a }), el("span", { class: cls || "", text: b })); }

// ------------------------------------------------------------------ conversa
function renderMensagens() {
  const box = $("#mensagens"); box.replaceChildren();
  for (const m of S.mensagens) box.append(msgEl(m));
  box.scrollTop = box.scrollHeight;
}
function msgEl(m) {
  const cls = ["msg", m.de, m.tipo].join(" ");
  const e = el("div", { class: cls, "data-id": m.id },
    el("div", { class: "quem" }, NOME[m.de] || m.de, el("time", { text: hora(m.ts) })), el("div", { class: "corpo", text: m.texto }));
  if (m.tipo === "aprovacao") {
    const ap = ((S.tarefa && S.tarefa.aprovacoes) || []).find((a) => a.id === m.aprovacao);
    if (!ap || ap.resolvida) {
      e.classList.add("resolvida");
      if (ap) e.append(el("div", { class: "dica", text: "Respondido: " + (ap.opcoes.find((o) => o.id === ap.escolha) || {}).rotulo }));
    } else {
      e.append(el("div", { class: "opcoes" }, ap.opcoes.map((o) => el("button", { class: o.id === ap.opcoes[0].id ? "" : "sec",
        onclick: () => api("/api/responder", { aprovacao: ap.id, escolha: o.id }) }, o.rotulo))));
    }
  }
  if (m.nodo) e.addEventListener("click", () => { abrirAba("exec"); selecionar(m.nodo); });
  return e;
}
function addMensagem(m) {
  S.mensagens.push(m);
  const box = $("#mensagens");
  const perto = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  box.append(msgEl(m));
  if (perto || m.de === "voce" || ["aprovacao", "resultado", "interrompida"].includes(m.tipo)) box.scrollTop = box.scrollHeight;
}
function renderBotoes() {
  const t = S.tarefa;
  const rodando = t && t.status === "executando";
  $("#btn-parar").disabled = !rodando;
  $("#btn-enviar").disabled = !!rodando;
  const pend = t && t.aprovacoes.some((a) => !a.resolvida);
  $("#btn-retomar").hidden = !(t && ["interrompida", "pausada", "erro"].includes(t.status) && !pend);
  $("#tarefa-status").textContent = t ? TSTATUS[t.status] || t.status : "";
  if (!rodando) $("#ao-vivo").hidden = true;
}
function aoVivo(d) {
  const t = S.tarefa; if (!t || d.tarefa !== t.id) return;
  const n = t.nodes.find((x) => x.id === d.nodo); const ev = d.ev;
  let s = "";
  if (ev.t === "text") s = "escreveu: " + ev.text.replace(/\s+/g, " ").slice(0, 140);
  else if (ev.t === "tool") s = (ev.ferramenta ? "usando " + FERR[ev.ferramenta] + " — " : "ferramenta ") + (ev.command || ev.name);
  else if (ev.t === "tool_end") s = (ev.ok ? "✓ " : "✗ ") + (ev.command || ev.name);
  else if (ev.t === "file") s = "arquivo: " + ev.path;
  else if (ev.t === "start") s = "iniciou o processo";
  else return;
  const box = $("#ao-vivo"); box.hidden = false; box.replaceChildren(el("b", { text: `${NOME[ev.agente]} · ${n ? n.titulo : ""}: ` }), s);
  VIVO[d.nodo] = s; const v = document.getElementById("vivo-" + d.nodo); if (v) v.textContent = s;
}

// ------------------------------------------------------------------ abas do painel central
function abrirAba(nome) {
  const mapa = nome === "mapa";
  $("#aba-mapa").setAttribute("aria-selected", String(mapa)); $("#aba-exec").setAttribute("aria-selected", String(!mapa));
  $("#aba-mapa").tabIndex = mapa ? 0 : -1; $("#aba-exec").tabIndex = mapa ? -1 : 0;
  $("#painel-mapa").hidden = !mapa; $("#painel-exec").hidden = mapa;
  if (!mapa && Cerebro.estaAberto()) Cerebro.fechar();
  Cerebro.definirVisivel(mapa); // pausa a animação do cérebro quando o mapa está oculto
  if (!mapa) renderExecucao();
}

// ------------------------------------------------------------------ aba Execução
const VIVO = {};
function renderGrafo() { renderExecucao(); sinalAba(); }
function sinalAba() {
  const t = S.tarefa, sinal = $("#aba-exec-sinal");
  const pend = t ? t.aprovacoes.filter((a) => !a.resolvida).length : 0;
  sinal.hidden = !(pend || (t && t.status === "executando"));
  sinal.className = "sinal " + (pend ? "pendente" : "rodando");
  sinal.textContent = pend ? `⚠ ${pend}` : "●";
  sinal.title = pend ? `${pend} aprovação(ões) pendente(s)` : "Tarefa em execução";
}
function chipEstado(e) { return el("span", { class: "estado " + e, text: ESTADO[e] || e }); }
function renderExecucao() {
  sinalAba();
  const box = $("#execucao"); if (!box || $("#painel-exec").hidden) return;
  const t = S.tarefa;
  box.replaceChildren();
  if (!t) { box.append(el("p", { class: "dica vazio-exec", text: "Nenhuma tarefa ainda. Envie um pedido na conversa e acompanhe aqui o plano, os agentes, os testes e o resultado." })); return; }
  const rodando = t.status === "executando";
  const modo = t.modo === "juntos" ? `Trabalhar juntos — ${NOME[t.papeis.planejador]} planeja e revisa, ${NOME[t.papeis.implementador]} implementa e testa` : "Só " + NOME[t.modo];
  const pendentes = t.aprovacoes.filter((a) => !a.resolvida);
  box.append(el("div", { class: "exec-cab" },
    el("div", {}, el("div", { class: "exec-pedido", text: t.pedido }), el("div", { class: "meta", text: modo })),
    el("div", { class: "exec-acoes" }, el("span", { class: "chip", text: TSTATUS[t.status] || t.status }),
      el("button", { class: "perigo mini", disabled: !rodando, onclick: () => api("/api/parar") }, "Parar"),
      ["interrompida", "pausada", "erro"].includes(t.status) && !pendentes.length ? el("button", { class: "sec mini", onclick: () => api("/api/retomar", { tarefa: t.id }) }, "Retomar") : null)));
  const esc = quemEscreve(t);
  box.append(el("div", { class: "exec-escrita " + esc.cls, role: "status" }, el("b", { text: esc.cls === "escrita" ? "✎ " : "🔒 " }), esc.texto));
  // aprovações pendentes
  for (const ap of pendentes) {
    box.append(el("div", { class: "exec-aprov", role: "alert" }, el("b", { text: "Aprovação pendente" }), el("p", { text: ap.texto }),
      el("div", { class: "opcoes" }, ap.opcoes.map((o, i) => el("button", { class: i ? "sec mini" : "mini", onclick: () => api("/api/responder", { aprovacao: ap.id, escolha: o.id }) }, o.rotulo)))));
  }
  // plano apresentado pela IA
  const plan = t.nodes.find((n) => n.tipo === "planejar"), st = plan && plan.estruturado;
  if (plan) {
    const sec = el("section", { class: "exec-sec" }, el("h4", {}, "Plano ", el("span", { class: "ag " + plan.agente, text: "· " + (NOME[plan.agente] || plan.agente) })));
    if (st && st.plano) {
      sec.append(el("ol", {}, st.plano.map((p) => el("li", { text: p }))));
      if (st.criterios && st.criterios.length) sec.append(el("div", { class: "meta", text: "Critérios de aceitação:" }), el("ul", {}, st.criterios.map((c) => el("li", { text: c }))));
    } else sec.append(el("p", { class: "dica", text: plan.estado === "em_execucao" ? "O planejador está inspecionando o projeto…" : "Plano ainda não disponível." }));
    box.append(sec);
  }
  // etapas (cartões): agente responsável, progresso, testes
  const lista = el("div", { class: "exec-etapas" });
  for (const n of t.nodes) {
    if (n.tipo === "pedido") continue;
    const dur = n.inicio ? Math.round(((n.fim || Date.now() / 1000) - n.inicio)) + " s" : "";
    const tt = n.testes || {}, temTestes = tt.rodou && tt.rodou.length;
    const card = el("button", { class: `exec-card ${n.estado}${S.sel === n.id ? " sel" : ""}`, "data-no": n.id, onclick: () => selecionar(n.id) },
      el("span", { class: "exec-ico", text: ICONE[n.tipo] || "•" }),
      el("span", { class: "exec-corpo" },
        el("span", { class: "exec-linha1" }, el("b", { text: n.titulo }), chipEstado(n.estado)),
        el("span", { class: "exec-linha2" }, el("span", { class: "ag " + n.agente, text: NOME[n.agente] || n.agente }),
          n.escrita != null ? (n.escrita ? " · com escrita" : " · somente leitura") : "",
          dur ? el("span", { class: "exec-dur", "data-inicio": n.estado === "em_execucao" ? n.inicio : null, text: " · " + dur }) : "",
          (n.arquivos || []).length ? ` · ${n.arquivos.length} arquivo(s)` : "",
          temTestes ? ` · testes: ${(tt.passou || []).length}/${tt.rodou.length} passaram${(tt.falhou || []).length ? `, ${tt.falhou.length} falharam` : ""}` : ""),
        n.motivo ? el("span", { class: "exec-motivo", text: n.motivo }) : null,
        n.estado === "em_execucao" ? el("span", { class: "exec-vivo", id: "vivo-" + n.id, text: VIVO[n.id] || "trabalhando…" }) : null,
        n.estado === "em_execucao" ? el("span", { class: "exec-barra" }) : null));
    lista.append(card);
  }
  box.append(el("section", { class: "exec-sec" }, el("h4", { text: "Etapas" }), lista));

  // arquivos alterados (resumo final ou, durante a tarefa, a soma das etapas de escrita)
  const r = t.resumo_final;
  const mudancas = r ? r.mudancas : Object.values(Object.fromEntries(t.nodes.flatMap((n) => n.arquivos || []).map((c) => [c.caminho, c])));
  box.append(el("section", { class: "exec-sec" }, el("h4", { text: `Arquivos alterados (${mudancas.length})` }),
    mudancas.length ? el("ul", { class: "exec-arquivos" }, mudancas.slice(0, 60).map((c) => el("li", {}, el("span", { class: "tag-mud " + c.tipo, text: c.tipo }), " ", el("code", { text: c.caminho }))))
      : el("p", { class: "dica", text: rodando ? "Nenhum arquivo alterado até agora." : "Nenhum arquivo do projeto foi alterado." })));

  // diff (resumo final; durante a tarefa, abra a etapa de escrita para ver o diff dela)
  const secDiff = el("section", { class: "exec-sec" }, el("h4", { text: "Diff" }));
  if (r && r.diff) secDiff.append(blocoDiff(r.diff, r.diffstat));
  else if (r && mudancas.length) secDiff.append(el("p", { class: "dica", text: "Sem diff: a pasta não é um repositório Git. A lista acima mostra o que mudou." }));
  else {
    const comDiff = t.nodes.filter((n) => n.tem_diff);
    secDiff.append(comDiff.length
      ? el("div", { class: "opcoes" }, comDiff.map((n) => el("button", { class: "sec mini", onclick: () => selecionar(n.id) }, `Ver diff de ${n.titulo}`)))
      : el("p", { class: "dica", text: "O diff aparece aqui quando uma etapa de escrita alterar arquivos." }));
  }
  box.append(secDiff);

  // testes executados, por rodada
  const rodadas = t.nodes.filter((n) => n.tipo === "testar" && n.testes);
  const secTestes = el("section", { class: "exec-sec" }, el("h4", { text: "Testes" }));
  if (!rodadas.length) secTestes.append(el("p", { class: "dica", text: t.nodes.some((n) => n.tipo === "testar") ? "Aguardando o resultado dos testes…" : "Nenhum teste registrado ainda." }));
  for (const n of rodadas) {
    const tt = n.testes, lista2 = (k) => (tt[k] || []).map((x) => (typeof x === "string" ? x : `${x.item}: ${x.motivo}`));
    secTestes.append(el("div", { class: "exec-testes" }, el("div", { class: "meta" }, `${n.titulo} · `, el("span", { class: "ag " + n.agente, text: NOME[n.agente] || n.agente })),
      lista2("passou").map((x) => el("div", { class: "t-ok", text: "✓ " + x })),
      lista2("falhou").map((x) => el("div", { class: "t-falha", text: "✗ " + x })),
      lista2("nao_rodou").map((x) => el("div", { class: "t-nao", text: "– não rodou: " + x }))));
  }
  box.append(secTestes);

  // parecer do revisor (última revisão)
  const rev = [...t.nodes].reverse().find((n) => n.tipo === "revisar");
  if (rev) {
    const er = rev.estruturado || {};
    const sec = el("section", { class: "exec-sec" }, el("h4", {}, "Parecer do revisor ", el("span", { class: "ag " + rev.agente, text: "· " + (NOME[rev.agente] || rev.agente) + " (somente leitura)" })));
    if (er.veredito) {
      sec.append(el("p", {}, el("span", { class: "veredito " + er.veredito, text: er.veredito === "aprovado" ? "Aprovado" : "Pede mudanças" }),
        (er.problemas || []).length ? ` · ${er.problemas.length} apontamento(s)` : " · nenhum problema apontado"));
      if ((er.problemas || []).length) sec.append(el("ul", {}, er.problemas.map((p) => el("li", {}, el("b", { text: `[${p.gravidade || "?"}] ` }), p.arquivo ? el("code", { text: p.arquivo + " " }) : "", p.descricao || "", p.sugestao ? el("div", { class: "dica", text: "Sugestão: " + p.sugestao }) : ""))));
      const texto = (rev.saida || "").replace(/```selecktus[\s\S]*?```/g, "").trim();
      if (texto) sec.append(el("details", {}, el("summary", { text: "Ler o parecer completo" }), el("pre", { class: "exec-parecer", text: texto })));
    } else sec.append(el("p", { class: "dica", text: rev.estado === "em_execucao" ? "O revisor está analisando o diff e os testes…" : "Parecer ainda não disponível." }));
    box.append(sec);
  }

  // resultado e pendências
  if (r) {
    const sec = el("section", { class: "exec-sec exec-res" }, el("h4", { text: "Resultado" }));
    sec.append(el("p", {}, r.veredito ? `Revisão: ${r.veredito === "aprovado" ? "aprovada" : "pede mudanças"}. ` : "", `${r.mudancas.length} arquivo(s) alterado(s). Testes: rodou ${r.testes.rodou.length}, passou ${r.testes.passou.length}, falhou ${r.testes.falhou.length}.`));
    if (r.pendencias.length) sec.append(el("div", { class: "meta", text: "Pendências:" }), el("ul", {}, r.pendencias.map((p) => el("li", { text: p }))));
    box.append(sec);
  }
}

// quem pode escrever no projeto agora (a trava é de um escritor por vez; a revisão trava a escrita)
function quemEscreve(t) {
  const rodando = t.nodes.filter((n) => n.estado === "em_execucao");
  const esc = rodando.find((n) => n.escrita);
  if (esc) return { cls: "escrita", texto: `Escrevendo no projeto: ${NOME[esc.agente] || esc.agente} (${esc.titulo}). Os outros agentes só leem.` };
  const rev = rodando.find((n) => n.tipo === "revisar");
  if (rev) return { cls: "leitura", texto: `Escrita travada: ${NOME[rev.agente] || rev.agente} está revisando em somente leitura. Nenhuma correção começa até a revisão terminar.` };
  if (rodando.length) return { cls: "leitura", texto: `${rodando.map((n) => `${NOME[n.agente] || n.agente} (${n.titulo})`).join(", ")} em somente leitura. Ninguém está escrevendo no projeto.` };
  return { cls: "livre", texto: t.status === "executando" ? "Aguardando a próxima etapa." : "Nenhum agente está trabalhando no projeto agora." };
}

// diff colorido (texto do Git; inserido como texto, nunca como HTML)
function blocoDiff(diff, stat) {
  const pre = el("pre", { class: "diff" });
  for (const linha of diff.split("\n")) {
    const c = linha.startsWith("+++") || linha.startsWith("---") ? "d-arq" : linha.startsWith("@@") ? "d-hunk" : linha.startsWith("+") ? "d-add" : linha.startsWith("-") ? "d-del" : linha.startsWith("diff ") || linha.startsWith("index ") ? "d-meta" : "";
    pre.append(el("span", { class: c, text: linha + "\n" }));
  }
  return el("div", {}, stat ? el("div", { class: "meta", text: stat.split("\n").pop() }) : null, pre);
}
// duração ao vivo das etapas em execução (sem redesenhar a aba inteira)
setInterval(() => {
  if ($("#painel-exec").hidden) return;
  document.querySelectorAll(".exec-dur[data-inicio]").forEach((e) => { e.textContent = " · " + Math.round(Date.now() / 1000 - Number(e.dataset.inicio)) + " s"; });
}, 1000);
function pulsoExecucao(d) { // pulso real do orquestrador: o cartão de destino pisca na cor do agente que entregou o trabalho
  const c = document.querySelector(`.exec-card[data-no="${CSS.escape(d.para)}"]`);
  if (!c) return;
  c.style.setProperty("--cor-pulso", { claude: "#ff9a5a", codex: "#3ee0b0" }[d.agente_de] || "#9fb3ff");
  c.classList.remove("pulso"); void c.offsetWidth; c.classList.add("pulso");
}

// ------------------------------------------------------------------ detalhes
async function selecionar(id) {
  S.sel = id;
  document.querySelectorAll(".exec-card").forEach((c) => c.classList.toggle("sel", c.dataset.no === id));
  try { S.detalhe = await api("/api/nodo", { id }); } catch { return; }
  renderDetalhe();
}
function renderDetalhe() {
  const n = S.detalhe, box = $("#detalhe"); box.replaceChildren();
  if (!n) { box.append(el("p", { class: "dica", text: "Clique num nó do grafo." })); return; }
  const dur = n.inicio ? ((n.fim || Date.now() / 1000) - n.inicio).toFixed(0) + " s" : "—";
  box.append(el("h3", {}, n.titulo, el("span", { class: "estado " + n.estado, text: ESTADO[n.estado] })));
  box.append(el("div", { class: "meta" }, "Agente: ", el("span", { class: "ag " + n.agente, text: NOME[n.agente] || n.agente }),
    n.handoff_de ? ` (assumiu do ${NOME[n.handoff_de]})` : "", ` · duração ${dur}`, n.sessao ? ` · sessão ${n.sessao.slice(0, 8)}…` : "",
    n.escrita != null ? (n.escrita ? " · com escrita" : " · somente leitura") : ""));
  if (n.motivo) box.append(sec("Motivo", el("p", { text: n.motivo })));
  const fer = [...new Set([...(n.ferramentas_usadas || []), n.ferramenta_ativa].filter(Boolean))];
  if (fer.length) box.append(sec("Ferramentas usadas", fer.map((f) => el("span", { class: "tag " + f, text: FERR[f] + (n.ferramenta_ativa === f ? " (em uso)" : "") }))));
  if ((n.limitacoes || []).length) box.append(sec("Limitações registradas", el("ul", {}, n.limitacoes.map((l) => el("li", { text: l })))));
  box.append(sec("Contexto recebido", n.contexto ? el("details", {}, el("summary", { text: `${n.contexto.length} caracteres — expandir` }), el("pre", { text: n.contexto })) : el("p", { class: "dica", text: "—" })));
  box.append(sec("Saída", n.saida ? el("pre", { text: n.saida }) : el("p", { class: "dica", text: n.estado === "em_execucao" ? "Em andamento — acompanhe os eventos abaixo." : "Nenhuma saída." })));
  const arq = n.arquivos || [];
  box.append(sec("Arquivos alterados", arq.length ? el("ul", {}, arq.map((a) => el("li", {}, el("code", { text: a.caminho }), " — " + a.tipo))) : el("p", { class: "dica", text: n.escrita === false ? "Etapa somente leitura." : "Nenhum." })));
  if (n.diff) box.append(sec("Diff desta etapa (em relação ao último commit)", blocoDiff(n.diff)));
  const t = n.testes;
  if (t && Object.values(t).some((v) => v && v.length)) {
    const lst = (k, rot) => (t[k] || []).length ? el("div", {}, el("b", { text: rot + ": " }), el("ul", {}, t[k].map((x) => el("li", { text: typeof x === "string" ? x : `${x.item}: ${x.motivo}` })))) : null;
    box.append(sec("Resultados dos testes", el("div", { class: "testes" }, lst("rodou", "Rodou"), lst("passou", "Passou"), lst("falhou", "Falhou"), lst("nao_rodou", "Não rodou"))));
  } else if (["testar", "entregar"].includes(n.tipo)) box.append(sec("Resultados dos testes", el("p", { class: "dica", text: "Nenhum teste registrado." })));
  const st = n.estruturado;
  if (st && n.tipo === "revisar") box.append(sec("Revisão", el("p", { text: "Veredito: " + (st.veredito || "?") }),
    el("ul", {}, (st.problemas || []).map((p) => el("li", { text: `[${p.gravidade}] ${p.arquivo || ""} ${p.descricao || ""}` })))));
  if ((n.pendencias || []).length) box.append(sec("Pendências", el("ul", {}, n.pendencias.map((p) => el("li", { text: p })))));
  const evs = el("div", { class: "eventos", id: "eventos" });
  (n.eventos || []).forEach((ev) => evs.append(evEl(ev)));
  box.append(sec(`Eventos do processo (${(n.eventos || []).length})`, evs));
  evs.scrollTop = evs.scrollHeight;
}
function sec(t, ...c) { return el("section", {}, el("h4", { text: t }), ...c); }
function evEl(ev) {
  let k = ev.t, txt = "", cls = "ev";
  switch (ev.t) {
    case "start": txt = ev.argv.join(" "); k = "processo"; break;
    case "session": txt = ev.id; k = "sessão"; break;
    case "text": txt = ev.text; cls += " txt"; k = "texto"; break;
    case "thinking": txt = ev.text; k = "raciocínio"; break;
    case "tool": txt = (ev.ferramenta ? `[${FERR[ev.ferramenta]}] ` : "") + (ev.command || ev.name + " " + (ev.detail || "")); k = "ferramenta"; if (ev.ferramenta) cls += " mcp"; break;
    case "tool_end": txt = (ev.ok ? "ok " : "falhou ") + (ev.command || ev.name) + (ev.output ? "\n" + ev.output.slice(0, 600) : ""); k = "resultado"; if (!ev.ok) cls += " err"; break;
    case "file": txt = `${ev.kind || ""} ${ev.path}`; k = "arquivo"; break;
    case "mcp": txt = `${ev.server}: ${ev.status}`; k = "mcp"; cls += " mcp"; break;
    case "usage": txt = JSON.stringify(ev); k = "uso"; break;
    default: txt = ev.text || JSON.stringify(ev);
  }
  if (/erro|falh/i.test(k) || (ev.t === "log" && /erro/i.test(txt))) cls += " err";
  return el("div", { class: cls }, el("span", { class: "k", text: k + " " }), txt);
}

// ------------------------------------------------------------------ eventos do servidor
function aplicarTarefa(t) {
  S.tarefa = t; renderGrafo(); renderBotoes();
  document.querySelectorAll(".msg.aprovacao").forEach((e) => { const m = S.mensagens.find((x) => x.id === e.dataset.id); if (m) e.replaceWith(msgEl(m)); });
}
function conectar() {
  const es = new EventSource("/api/eventos?t=" + encodeURIComponent(TOKEN));
  es.onmessage = (m) => {
    const { tipo, dados } = JSON.parse(m.data);
    if (tipo === "status") { S.status = dados; renderPills(); primeiroUso(); }
    else if (tipo === "config") { S.config = dados; renderTopo(); }
    else if (tipo === "task") aplicarTarefa(dados);
    else if (tipo === "nodo") {
      if (!S.tarefa || S.tarefa.id !== dados.tarefa) return;
      const i = S.tarefa.nodes.findIndex((n) => n.id === dados.nodo.id);
      if (i >= 0) S.tarefa.nodes[i] = dados.nodo; else S.tarefa.nodes.push(dados.nodo);
      renderGrafo();
      if (S.sel === dados.nodo.id) selecionar(S.sel);
    } else if (tipo === "evento") {
      aoVivo(dados);
      if (S.sel === dados.nodo && S.detalhe) { S.detalhe.eventos = S.detalhe.eventos || []; S.detalhe.eventos.push(dados.ev); const b = $("#eventos"); if (b) { b.append(evEl(dados.ev)); b.scrollTop = b.scrollHeight; } }
    } else if (tipo === "pulso") { if (S.tarefa && dados.tarefa === S.tarefa.id) pulsoExecucao(dados); }
    else if (tipo === "voz") vozEstado(dados);
    else if (tipo === "voz_nivel") $("#voz-nivel").style.width = Math.round(dados.nivel * 100) + "%";
    else if (tipo === "voz_intencao") vozIntencao(dados);
    else if (tipo === "voz_resultado") vozResultado(dados);
    else if (tipo === "voz_controle") vozControle(dados);
    else if (tipo === "mensagem") { addMensagem(dados); if (dados.tipo === "resultado" || dados.tipo === "interrompida") $("#ao-vivo").hidden = true; }
  };
  es.onopen = () => carregar();
}
async function carregar() {
  const d = await api("/api/estado");
  S.config = d.config; S.status = d.status; S.mensagens = d.mensagens; S.tarefas = d.tarefas;
  aplicarLeve(!!d.config.modo_leve);
  vozCarregar();
  if (d.versao) { $("#versao").textContent = "v" + d.versao; document.title = "Selecktus " + d.versao; }
  renderTopo(); renderPills(); aplicarTarefa(d.tarefa); renderMensagens(); renderHistorico(); primeiroUso();
}
function renderHistorico() {
  const s = $("#historico"); s.replaceChildren(el("option", { value: "", text: "Tarefas anteriores…" }));
  for (const t of S.tarefas) s.append(el("option", { value: t.id, text: `${new Date(t.criada * 1000).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" })} · ${TSTATUS[t.status] || t.status} · ${t.pedido.slice(0, 50)}` }));
}

// ------------------------------------------------------------------ ações
$("#form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const texto = $("#texto").value.trim(); if (!texto) return;
  if (!S.config.pasta) { toast("Escolha a pasta do projeto primeiro."); return; }
  $("#btn-enviar").disabled = true;
  try { await api("/api/enviar", { texto }); $("#texto").value = ""; S.sel = null; S.detalhe = null; renderDetalhe(); abrirAba("exec"); }
  catch { $("#btn-enviar").disabled = false; }
});
$("#texto").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.ctrlKey) $("#form").requestSubmit(); });
$("#btn-parar").addEventListener("click", () => api("/api/parar"));
$("#btn-retomar").addEventListener("click", () => api("/api/retomar", { tarefa: S.tarefa && S.tarefa.id }));
$("#btn-pasta").addEventListener("click", async () => {
  if (window.selecktusDesktop) { // app desktop: seletor nativo do Windows
    const p = await window.selecktusDesktop.escolherPasta(S.config.pasta);
    if (p) { S.config = await api("/api/pasta", { pasta: p }); renderTopo(); }
    return;
  }
  api("/api/escolher-pasta").then((c) => { S.config = c; renderTopo(); });
});
$("#pasta").addEventListener("change", (e) => api("/api/pasta", { pasta: e.target.value }).then((c) => { S.config = c; renderTopo(); }).catch(() => renderTopo()));
document.querySelectorAll(".modos button").forEach((b) => b.addEventListener("click", () => api("/api/config", { modo: b.dataset.modo }).then((c) => { S.config = c; renderTopo(); })));
$("#btn-inverter").addEventListener("click", () => api("/api/config", { implementador: S.config.implementador === "codex" ? "claude" : "codex" }).then((c) => { S.config = c; renderTopo(); }));
$("#max-corr").addEventListener("change", (e) => api("/api/config", { max_correcoes: Number(e.target.value) }));
$("#status-pills").addEventListener("click", () => { $("#gaveta").hidden = false; renderGaveta(); });
$("#btn-fechar").addEventListener("click", () => ($("#gaveta").hidden = true));
$("#gaveta").addEventListener("click", (e) => { if (e.target.id === "gaveta") $("#gaveta").hidden = true; });
$("#btn-recheck").addEventListener("click", () => { api("/api/status", { mcp: true }); S.status.mcp = null; S.status.atualizando = true; renderGaveta(); });
$("#btn-nova").addEventListener("click", () => api("/api/nova-conversa").then((d) => { S.mensagens = []; renderMensagens(); aplicarTarefa(null); S.sel = null; S.detalhe = null; renderDetalhe(); }));
$("#historico").addEventListener("change", (e) => { if (e.target.value) api("/api/abrir-tarefa", { id: e.target.value }).then((t) => { aplicarTarefa(t); S.sel = null; S.detalhe = null; renderDetalhe(); }); e.target.value = ""; });

Cerebro.iniciar({
  wrap: $("#mapa-wrap"), canvas: $("#cerebro"), painel: $("#projetos"), tabela: $("#proj-tabela"), api, toast,
  aoTransicao: (k) => { // transição contínua: grafo de etapas some enquanto o mapa do projeto aparece
    // a coluna "Detalhes da etapa" recolhe no mesmo ritmo, dando espaço ao mapa e ao painel Projetos
    const areas = $(".areas");
    if (k > 0 && !areas.dataset.larguras) {
      const cols = [...areas.children].map((c) => c.getBoundingClientRect().width);
      areas.dataset.larguras = JSON.stringify(cols);
    }
    if (areas.dataset.larguras) {
      const [c1, , c3] = JSON.parse(areas.dataset.larguras);
      areas.style.gridTemplateColumns = `${c1}px minmax(0,1fr) ${(c3 * (1 - k)).toFixed(1)}px`;
      $(".painel.detalhes").style.visibility = k > 0.98 ? "hidden" : "";
      if (k === 0) { areas.style.gridTemplateColumns = ""; delete areas.dataset.larguras; }
    }
    $("#mapa-wrap").classList.toggle("modo-projeto", k > 0.3);
    $("#ctrl-projeto").setAttribute("aria-pressed", String(k > 0.5));
    if (k === 0) $("#projetos").hidden = true;
  },
});
$("#aba-mapa").addEventListener("click", () => abrirAba("mapa"));
$("#aba-exec").addEventListener("click", () => abrirAba("exec"));
$(".abas").addEventListener("keydown", (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { const ir = $("#aba-mapa").getAttribute("aria-selected") === "true" ? "exec" : "mapa"; abrirAba(ir); $(ir === "mapa" ? "#aba-mapa" : "#aba-exec").focus(); } });
function aplicarLeve(v) { Cerebro.definirLeve(v); $("#ctrl-leve").setAttribute("aria-pressed", String(!!v)); }
window.__modoLeve = aplicarLeve; // usado pelo modo de medição
$("#ctrl-leve").addEventListener("click", () => { const v = $("#ctrl-leve").getAttribute("aria-pressed") !== "true"; aplicarLeve(v); api("/api/config", { modo_leve: v }); });
$("#ctrl-vista").addEventListener("click", () => Cerebro.reiniciarVista());
$("#ctrl-projeto").addEventListener("click", () => { if (!S.config.pasta) return toast("Escolha a pasta do projeto primeiro."); Cerebro.alternarProjeto(); });
$("#proj-fechar").addEventListener("click", () => Cerebro.fechar());
$("#proj-atualizar").addEventListener("click", () => Cerebro.recarregar());
$("#proj-pasta").addEventListener("click", () => $("#btn-pasta").click());
conectar();

// ------------------------------------------------------------------ assistente de voz (transcrição local, Vosk)
const VOZ_ESTADO = { desligado: "Microfone desligado", carregando: "Carregando reconhecedor…", aguardando: "Aguardando “Selecktus”",
  ouvindo: "Ouvindo…", processando: "Processando…", executando: "Executando…", erro: "Microfone indisponível" };
const VOZ = { estado: "desligado", falada: false, contagens: {} };
function vozEstado(d) {
  VOZ.estado = d.estado;
  const chip = $("#voz-estado"); chip.textContent = d.estado === "erro" && d.erro ? d.erro : (d.descricao && d.estado === "executando" ? "Executando: " + d.descricao : VOZ_ESTADO[d.estado] || d.estado);
  chip.className = "voz-estado " + d.estado;
  $("#voz").dataset.estado = d.estado;
  $("#voz-mic").setAttribute("aria-pressed", String(["ouvindo", "aguardando", "carregando"].includes(d.estado)));
  $("#voz-parcial").textContent = d.parcial || (d.estado === "processando" && d.texto ? "“" + d.texto + "”" : "");
  if (typeof d.palavra_chave === "boolean") $("#voz-palavra").checked = d.palavra_chave;
  if (d.aviso) toast(d.aviso);
  if (d.estado === "erro" && d.erro) toast(d.erro);
  if (!["ouvindo", "aguardando"].includes(d.estado)) $("#voz-nivel").style.width = "0";
}
function falar(t) {
  if (!VOZ.falada || !window.speechSynthesis) return;
  const u = new SpeechSynthesisUtterance(t); u.lang = "pt-BR";
  const v = speechSynthesis.getVoices().find((x) => x.lang === "pt-BR"); if (v) u.voice = v;
  speechSynthesis.cancel(); speechSynthesis.speak(u);
}
function msgVoz(cls, ...conteudo) {
  const e = el("div", { class: "msg selecktus msg-voz " + (cls || "") }, el("div", { class: "quem" }, "Selecktus · voz", el("time", { text: hora(Date.now() / 1000) })), ...conteudo);
  const box = $("#mensagens"); box.append(e); box.scrollTop = box.scrollHeight; return e;
}
function responderVoz(id, escolha, card) {
  clearInterval(VOZ.contagens[id]); delete VOZ.contagens[id];
  if (card) card.querySelectorAll("button").forEach((b) => (b.disabled = true));
  return api("/api/voz/responder", { id, escolha }).catch(() => {});
}
function vozIntencao(it) {
  const ouvido = el("div", { class: "dica", text: `Ouvi: “${it.ouvido}” · confiança ${Math.round((it.confianca || 0) * 100)}%` });
  if (it.origem === "ditado") { // ditado: o texto vai para a caixa para o usuário corrigir antes de enviar
    const caixa = $("#texto"); caixa.value = (caixa.value ? caixa.value + " " : "") + it.texto; caixa.focus();
    const simples = ["youtube_abrir", "youtube_pesquisar", "abrir_app", "clicar"].includes(it.tipo);
    const card = msgVoz("", el("div", { text: "Transcrição colocada na caixa de texto. Corrija se precisar e envie." }), ouvido);
    if (simples) card.append(el("div", { class: "opcoes" }, el("button", { class: "mini", onclick: () => { responderVoz(it.id, "executar", card); caixa.value = ""; } }, "Executar: " + it.descricao)));
    return;
  }
  if (["youtube_abrir", "youtube_pesquisar", "abrir_app", "clicar"].includes(it.tipo)) { msgVoz("", el("div", { text: "→ " + it.descricao }), ouvido); return; }
  if (it.tipo === "confirmar") {
    const card = msgVoz("aprovacao", el("b", { text: "Confirmação necessária" }), el("div", {}, "Ação: ", el("b", { text: it.acao })), el("div", {}, "Alvo: ", el("b", { text: it.alvo })), ouvido);
    card.append(el("div", { class: "opcoes" }, el("button", { class: "mini", onclick: () => responderVoz(it.id, "confirmar", card) }, "Confirmar"),
      el("button", { class: "sec mini", onclick: () => responderVoz(it.id, "cancelar", card) }, "Cancelar")));
    falar(`Confirma: ${it.acao}, ${it.alvo}?`); return;
  }
  if (it.tipo === "esclarecer") {
    const card = msgVoz("aprovacao", el("b", { text: "Pode esclarecer?" }), el("div", { text: it.descricao }), ouvido);
    card.append(el("div", { class: "opcoes" },
      el("button", { class: "mini", onclick: () => { responderVoz(it.id, "cancelar", card); $("#texto").value = it.texto; $("#texto").focus(); } }, "Corrigir no texto"),
      el("button", { class: "sec mini", onclick: () => responderVoz(it.id, "tarefa", card) }, "Enviar como tarefa"),
      el("button", { class: "sec mini", onclick: () => responderVoz(it.id, "cancelar", card) }, "Cancelar")));
    falar("Não entendi bem. Pode repetir?"); return;
  }
  if (it.tipo === "tarefa") { // tarefa de programação: contagem curta para corrigir ou cancelar
    let s = 6;
    const info = el("div", { text: `Enviar aos agentes em ${s}s (${$("#papeis").style.display === "none" ? "modo atual" : "Trabalhar juntos"}): “${it.texto}”` });
    const card = msgVoz("", info, ouvido);
    card.append(el("div", { class: "opcoes" }, el("button", { class: "mini", onclick: () => responderVoz(it.id, "executar", card) }, "Enviar agora"),
      el("button", { class: "sec mini", onclick: () => { responderVoz(it.id, "cancelar", card); $("#texto").value = it.texto; $("#texto").focus(); } }, "Corrigir"),
      el("button", { class: "sec mini", onclick: () => responderVoz(it.id, "cancelar", card) }, "Cancelar")));
    VOZ.contagens[it.id] = setInterval(() => { s--; info.firstChild.textContent = info.textContent.replace(/em \d+s/, `em ${s}s`); if (s <= 0) { responderVoz(it.id, "executar", card); abrirAba("exec"); } }, 1000);
  }
}
function vozResultado(r) {
  if (r.cancelado) { msgVoz("", el("div", { class: "dica", text: "Cancelado: " + r.descricao })); return; }
  if (r.ok) { msgVoz("", el("div", { text: "✓ " + r.descricao + (r.janela ? ` · ${r.janela}` : "") + (r.metodo ? ` · ${r.metodo}` : "") })); falar(r.descricao); }
  else { msgVoz("erro", el("div", { text: "✗ " + r.descricao + ": " + (r.erro || "falhou") })); falar("Não consegui. " + (r.erro || "")); }
}
function vozControle(d) {
  const b = $("#voz-controle");
  if (d.fim) { b.hidden = true; if (d.interrompido) toast("Assistente interrompido."); return; }
  b.hidden = false; b.replaceChildren(el("b", { text: "Controlando: " }), `${d.janela}${d.processo ? " (" + d.processo + ")" : ""} — ${d.acao || ""} · Ctrl+Alt+End interrompe`);
}
function vozInterromper() {
  Object.keys(VOZ.contagens).forEach((id) => { clearInterval(VOZ.contagens[id]); delete VOZ.contagens[id]; });
  if (window.speechSynthesis) speechSynthesis.cancel();
  api("/api/voz/interromper");
}
async function vozCarregar() {
  try {
    const v = await api("/api/voz/estado");
    VOZ.falada = !!v.resposta_falada; $("#voz-falada").checked = VOZ.falada;
    $("#voz-privacidade").textContent = v.modelo
      ? `🔒 Transcrição local (Vosk ${v.modelo}): nenhum áudio sai do PC e nenhum áudio é salvo. Microfone: ${v.microfone || "não encontrado"}. Apps autorizados: ${v.apps.join(", ")}.`
      : "Modelo de voz não instalado: o ditado e a palavra-chave ficam indisponíveis; digite normalmente.";
    vozEstado({ estado: v.estado, palavra_chave: v.palavra_chave, erro: v.erro });
  } catch {}
}
$("#voz-mic").addEventListener("click", () => api("/api/voz/ditar"));
$("#voz-palavra").addEventListener("change", (e) => api("/api/voz/palavra", { ligar: e.target.checked }));
$("#voz-falada").addEventListener("change", (e) => { VOZ.falada = e.target.checked; api("/api/voz/resposta-falada", { ligar: VOZ.falada }); });
$("#voz-desligar").addEventListener("click", () => { $("#voz-palavra").checked = false; api("/api/voz/desligar"); });
$("#voz-mais").addEventListener("click", () => { const o = $("#voz-opcoes"); o.hidden = !o.hidden; $("#voz-mais").setAttribute("aria-expanded", String(!o.hidden)); });
if (window.selecktusDesktop && window.selecktusDesktop.onAtalho) {
  window.selecktusDesktop.onAtalho((n) => { // atalhos globais (Electron)
    if (n.startsWith("ocupado:")) toast("Atalho global ocupado por outro programa: " + n.slice(8) + ". Use o botão do microfone.");
    else if (n === "falar") api("/api/voz/ditar"); else vozInterromper();
  });
} else {
  document.addEventListener("keydown", (e) => { // navegador: atalhos só com a janela em foco
    if (e.ctrlKey && e.altKey && e.code === "KeyV") { e.preventDefault(); api("/api/voz/ditar"); }
    if (e.ctrlKey && e.altKey && e.key === "End") { e.preventDefault(); vozInterromper(); }
  });
}
