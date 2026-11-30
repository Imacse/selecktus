"use strict";
// Nuvem neural do Selecktus: névoa, neurônios de fundo com filamentos e pulsos elétricos.
// Canvas desenha a nuvem/pulsos; um SVG por cima guarda os nós clicáveis e os rótulos.

const Nuvem = (() => {
  const COR_AG = { claude: [255, 154, 90], codex: [62, 224, 176], voce: [159, 179, 255], selecktus: [192, 139, 255] };
  const COR_ESTADO = { na_fila: "#6b7796", em_execucao: "#45b6ff", concluido: "#3ddc84", bloqueado: "#ffc145", erro: "#ff5d6c", pulado: "#3a4561" };
  const reduzido = window.matchMedia("(prefers-reduced-motion: reduce)");
  let canvas, ctx, wrap, svg, dpr = 1, W = 0, H = 0, CX = 0, CY = 0, RX = 0, RY = 0;
  let fundo = [], filamentos = [], pulsos = [], flashes = [], nos = {}, arestas = [], tarefa = null;
  let ultimoQuadro = 0, ultimoAmbiente = 0, raf = 0, sujo = true, aoClicar = () => {}, selecionado = null;

  // ---------------------------------------------------------------- utilidades
  let semente = 1;
  const rnd = () => ((semente = (semente * 16807) % 2147483647) / 2147483647);
  const gauss = () => (rnd() + rnd() + rnd() - 1.5) / 1.5;
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
  const mistura = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
  const corAg = (ag) => COR_AG[ag] || [159, 179, 255];

  function bezier(a, b, curva) {
    // curva orgânica: pontos de controle deslocados perpendicularmente
    const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len, ny = dx / len, c = curva * len;
    const p1 = [a[0] + dx * 0.33 + nx * c, a[1] + dy * 0.33 + ny * c];
    const p2 = [a[0] + dx * 0.66 - nx * c * 0.6, a[1] + dy * 0.66 - ny * c * 0.6];
    const pts = [];
    for (let i = 0; i <= 48; i++) {
      const t = i / 48, u = 1 - t;
      pts.push([u * u * u * a[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * b[0],
                u * u * u * a[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * b[1]]);
    }
    return pts;
  }
  const ponto = (pts, k) => { const f = Math.min(pts.length - 1, Math.max(0, k * (pts.length - 1))); const i = Math.floor(f), r = f - i; const a = pts[i], b = pts[Math.min(i + 1, pts.length - 1)]; return [a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r]; };

  // ---------------------------------------------------------------- geometria da nuvem
  // lóbulos da nuvem: [deslocamento x, deslocamento y, espalhamento] (relativos aos raios)
  const LOBOS = [[-0.42, 0.02, 0.55], [0.38, -0.14, 0.55], [-0.06, 0.3, 0.5], [0.1, -0.32, 0.45], [0.02, 0.02, 0.8], [0.5, 0.28, 0.4], [-0.5, -0.3, 0.4]];
  function gerarFundo() {
    semente = 4242;
    const n = Math.round(Math.min(190, Math.max(80, (W * H) / 3600)));
    fundo = [];
    for (let i = 0; i < n; i++) {
      // distribuição orgânica: vários lóbulos sobrepostos
      const lobo = i % LOBOS.length, [ox, oy, esp] = LOBOS[lobo];
      const x = CX + (ox + gauss() * esp) * RX, y = CY + (oy + gauss() * esp) * RY;
      const dentro = ((x - CX) / RX) ** 2 + ((y - CY) / RY) ** 2;
      if (dentro > 1) { i--; continue; }
      const nucleo = rnd() < 0.08;
      fundo.push({ x, y, z: rnd(), fase: rnd() * 6.28, r: nucleo ? 2.2 + rnd() * 1.2 : 0.7 + rnd() * 1.5, nucleo });
    }
    filamentos = [];
    fundo.forEach((p, i) => {
      p.viz = [];
      const perto = fundo.map((q, j) => [j, (q.x - p.x) ** 2 + (q.y - p.y) ** 2]).sort((a, b) => a[1] - b[1]).slice(1, 4);
      for (const [j] of perto) {
        if (i < j || !fundo[j].viz.includes(i)) { filamentos.push([i, j]); }
        p.viz.push(j);
      }
    });
  }

  function posFundo(p, t) {
    const resp = reduzido.matches ? 1 : 1 + 0.014 * Math.sin(t * 0.45);
    const drift = reduzido.matches ? 0 : 3 * p.z;
    return [CX + (p.x - CX) * resp + Math.sin(t * 0.21 + p.fase) * drift, CY + (p.y - CY) * resp + Math.cos(t * 0.17 + p.fase) * drift];
  }

  // ---------------------------------------------------------------- layout dos nós da tarefa
  function layout(t) {
    const prof = {}, ent = {};
    t.nodes.forEach((n) => (ent[n.id] = []));
    t.edges.forEach((e) => ent[e.para] && ent[e.para].push(e.de));
    const depth = (id, seen = new Set()) => {
      if (prof[id] != null) return prof[id];
      if (seen.has(id)) return 0; seen.add(id);
      const ps = ent[id] || [];
      return (prof[id] = ps.length ? Math.max(...ps.map((p) => depth(p, seen))) + 1 : 0);
    };
    t.nodes.forEach((n) => depth(n.id));
    const maxD = Math.max(1, ...Object.values(prof));
    const porNivel = {};
    t.nodes.forEach((n) => (porNivel[prof[n.id]] = porNivel[prof[n.id]] || []).push(n.id));
    const pos = {};
    const larg = RX * 1.62, x0 = CX - larg / 2;
    for (const [d, ids] of Object.entries(porNivel)) {
      const k = Number(d) / maxD;
      const x = x0 + k * larg;
      const yb = CY + Math.sin(Number(d) * 1.15 + 0.4) * RY * 0.32;
      ids.forEach((id, i) => { pos[id] = [x, yb + (i - (ids.length - 1) / 2) * Math.min(RY * 0.55, 120)]; });
    }
    return { pos, espaco: larg / maxD };
  }

  function raioNo() { return Math.max(17, Math.min(28, Math.min(W, H) / 22)); }

  // ---------------------------------------------------------------- SVG (nós clicáveis)
  const SVGNS = "http://www.w3.org/2000/svg";
  function sv(tag, attrs = {}) { const e = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs)) if (v != null) { if (k === "text") e.textContent = v; else e.setAttribute(k, v); } return e; }
  const ICONE = { pedido: "✎", planejar: "☰", implementar: "⚒", testar: "⚗", revisar: "◉", corrigir: "↻", entregar: "➤" };
  const ESTADO = { na_fila: "na fila", em_execucao: "em execução", concluido: "concluído", bloqueado: "bloqueado", erro: "erro", pulado: "pulado" };
  const NOME = { claude: "Claude", codex: "Codex", voce: "Você", selecktus: "Selecktus" };

  function desenharSvg() {
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.replaceChildren();
    if (!tarefa) return;
    const { espaco } = layout(tarefa);
    const r = raioNo();
    const apertado = espaco < 110;
    const maxChars = Math.max(7, Math.floor((apertado ? espaco * 2 : espaco) / 7.2));
    const ordem = Object.values(nos).sort((a, b) => a.x - b.x).map((p) => p.n.id);
    for (const n of tarefa.nodes) {
      const p = nos[n.id]; if (!p) continue;
      const acima = apertado && ordem.indexOf(n.id) % 2 === 1; // alterna rótulos quando falta espaço
      const yRot = acima ? -r - 26 : r + 16, ySub = acima ? -r - 12 : r + 30;
      const cor = COR_ESTADO[n.estado] || COR_ESTADO.na_fila;
      const g = sv("g", { class: `no ${n.estado}${selecionado === n.id ? " sel" : ""}`, transform: `translate(${p.x.toFixed(1)},${p.y.toFixed(1)})`, tabindex: "0", role: "button", "aria-label": `${n.titulo}, ${NOME[n.agente] || n.agente}: ${ESTADO[n.estado]}` });
      g.append(sv("circle", { class: "alvo", r: r + 10 }));
      g.append(sv("circle", { class: "anel", r, stroke: cor, "stroke-dasharray": n.estado === "pulado" ? "4 4" : null }));
      g.append(sv("text", { class: "icone", y: r * 0.3, style: `font-size:${(r * 0.8).toFixed(0)}px;fill:${cor}`, text: ICONE[n.tipo] || "•" }));
      g.append(sv("circle", { cx: r * 0.72, cy: -r * 0.72, r: Math.max(4, r * 0.22), fill: rgba(corAg(n.agente), 1), stroke: "#070a12", "stroke-width": 2 }));
      const tit = n.titulo.length > maxChars ? n.titulo.slice(0, maxChars - 1) + "…" : n.titulo;
      g.append(sv("text", { class: "rot", y: yRot, text: tit }));
      g.append(sv("text", { class: "sub", y: ySub, text: `${NOME[n.agente] || n.agente} · ${ESTADO[n.estado]}` }));
      if ((n.estado === "bloqueado" || n.estado === "erro") && n.motivo) g.append(sv("text", { class: "sub", y: acima ? -r - 40 : r + 44, style: `fill:${cor}`, text: n.motivo.slice(0, maxChars + 4) }));
      const usadas = n.ferramentas_usadas || [];
      if (n.ferramenta_ativa || usadas.length) {
        const k = n.ferramenta_ativa || usadas[0], ativa = !!n.ferramenta_ativa;
        const fg = sv("g", { transform: `translate(-30,${acima ? r + 6 : -r - 22})`, class: ativa ? "ferr ativa" : "ferr" });
        fg.append(sv("rect", { width: 60, height: 16, rx: 8, fill: k === "blender" ? "#3a2a16" : "#26324f", stroke: ativa ? "#fff" : "none" }));
        fg.append(sv("text", { x: 30, y: 12, style: `font-size:10px;fill:${k === "blender" ? "#ffb46b" : "#8fb5ff"}`, text: (ativa ? "● " : "") + (k === "blender" ? "Blender" : "Studio") }));
        g.append(fg);
      }
      g.addEventListener("click", () => aoClicar(n.id));
      g.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); aoClicar(n.id); } });
      svg.append(g);
    }
  }

  // ---------------------------------------------------------------- estado
  function recalcular() {
    const box = wrap.getBoundingClientRect();
    W = Math.max(200, box.width); H = Math.max(200, box.height);
    dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    canvas.style.width = W + "px"; canvas.style.height = H + "px";
    CX = W / 2; CY = H * 0.47; RX = W * 0.46; RY = Math.min(H * 0.42, W * 0.62);
    gerarFundo();
    posicionar();
    sujo = true;
  }

  function posicionar() {
    nos = {}; arestas = [];
    if (!tarefa) { desenharSvg(); return; }
    const { pos } = layout(tarefa);
    for (const n of tarefa.nodes) if (pos[n.id]) nos[n.id] = { x: pos[n.id][0], y: pos[n.id][1], n };
    tarefa.edges.forEach((e, i) => {
      const a = nos[e.de], b = nos[e.para]; if (!a || !b) return;
      arestas.push({ de: e.de, para: e.para, pts: bezier([a.x, a.y], [b.x, b.y], (i % 2 ? 1 : -1) * 0.12) });
    });
    // cada nó da tarefa se liga a alguns neurônios de fundo próximos (integra à nuvem)
    for (const id in nos) {
      const p = nos[id];
      p.ligacoes = fundo.map((q, j) => [j, (q.x - p.x) ** 2 + (q.y - p.y) ** 2]).sort((a, b) => a[1] - b[1]).slice(0, 4).map((x) => x[0]);
    }
    desenharSvg();
  }

  function caminho(de, para) {
    const a = arestas.find((x) => x.de === de && x.para === para);
    if (a) return a.pts;
    const A = nos[de], B = nos[para]; if (!A || !B) return null;
    return bezier([A.x, A.y], [B.x, B.y], 0.22); // fonte de contexto sem aresta direta: arco pela nuvem
  }

  // ---------------------------------------------------------------- pulsos
  function pulso(de, para, opt = {}) {
    const pts = caminho(de, para); if (!pts) return;
    const A = nos[de], B = nos[para];
    const c1 = corAg(opt.agente_de || (A && A.n.agente)), c2 = corAg(opt.agente_para || (B && B.n.agente));
    flash(de, c1, 0.7);
    if (reduzido.matches) { flash(para, c2, 1); pulsos.push({ pts, c1, c2, t0: performance.now(), dur: 700, estatico: true }); sujo = true; return; }
    const len = pts.reduce((s, p, i) => (i ? s + Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) : 0), 0);
    pulsos.push({ pts, c1, c2, t0: performance.now(), dur: Math.max(650, Math.min(1500, len * 2.6)), destino: para, rastro: [], forte: true,
                  ramifica: opt.ramifica !== false && rnd() < 0.6, ramificou: false });
    acordar();
  }

  function ramificar(p, origem) {
    // o pulso se divide: um ramo segue por um filamento até neurônios de fundo e se apaga
    const alvos = fundo.map((q, j) => [j, (q.x - origem[0]) ** 2 + (q.y - origem[1]) ** 2]).sort((a, b) => a[1] - b[1]).slice(2, 6);
    const [j] = alvos[Math.floor(rnd() * alvos.length)] || [];
    if (j == null) return;
    const q = fundo[j], k = fundo[q.viz[0]] || q;
    const pts = bezier(origem, [q.x, q.y], 0.15).concat(bezier([q.x, q.y], [k.x, k.y], -0.1).slice(1));
    pulsos.push({ pts, c1: p.c1, c2: p.c2, t0: performance.now(), dur: 900, rastro: [], forte: false, alfa: 0.75 });
  }

  function ambiente(agora) {
    if (reduzido.matches || !fundo.length) return;
    const rodando = tarefa && tarefa.status === "executando";
    const intervalo = rodando ? 2400 : 1300;
    if (agora - ultimoAmbiente < intervalo) return;
    ultimoAmbiente = agora;
    // passeio por 2–4 filamentos de fundo
    let i = Math.floor(rnd() * fundo.length), pts = [];
    const passos = 2 + Math.floor(rnd() * 3);
    for (let s = 0; s < passos; s++) {
      const a = fundo[i], j = a.viz[Math.floor(rnd() * a.viz.length)], b = fundo[j];
      const seg = bezier([a.x, a.y], [b.x, b.y], (rnd() - 0.5) * 0.3);
      pts = pts.concat(pts.length ? seg.slice(1) : seg); i = j;
    }
    const cor = rnd() < 0.5 ? [120, 140, 255] : [170, 110, 255];
    pulsos.push({ pts, c1: cor, c2: cor, t0: agora, dur: 1800 + passos * 500, rastro: [], forte: false, alfa: 0.35 });
    // nó em execução emite faíscas discretas para a nuvem
    if (rodando) for (const id in nos) if (nos[id].n.estado === "em_execucao" && nos[id].ligacoes && rnd() < 0.8) {
      const p = nos[id], q = fundo[p.ligacoes[Math.floor(rnd() * p.ligacoes.length)]];
      pulsos.push({ pts: bezier([p.x, p.y], [q.x, q.y], 0.2), c1: corAg(p.n.agente), c2: corAg(p.n.agente), t0: agora, dur: 900, rastro: [], forte: false, alfa: 0.6 });
    }
  }

  function flash(id, cor, forca) { if (nos[id]) flashes.push({ id, cor, t0: performance.now(), dur: 900, forca }); acordar(); }

  // ---------------------------------------------------------------- desenho
  function quadro(agora) {
    raf = 0;
    const t = agora / 1000;
    const animado = !reduzido.matches && !document.hidden;
    if (animado && agora - ultimoQuadro < 30) { acordar(); return; } // ~30 fps
    ultimoQuadro = agora;
    ambiente(agora);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    // névoa: manchas azul-escuras e violeta que respiram
    ctx.globalCompositeOperation = "lighter";
    const resp = animado ? 0.5 + 0.5 * Math.sin(t * 0.45) : 0.5;
    const AZUL = [24, 46, 130], VIOLETA = [78, 36, 140], ANIL = [36, 30, 110];
    const manchas = [[-0.42, 0.02, 0.62, AZUL], [0.38, -0.14, 0.6, VIOLETA], [-0.06, 0.3, 0.55, ANIL], [0.1, -0.32, 0.5, AZUL],
                     [0.02, 0.02, 0.7, VIOLETA], [0.5, 0.28, 0.42, AZUL], [-0.5, -0.3, 0.42, VIOLETA], [-0.2, -0.05, 0.38, [20, 60, 150]]];
    manchas.forEach(([ox, oy, raio, c], i) => {
      const x = CX + ox * RX + (animado ? Math.sin(t * 0.13 + i) * RX * 0.05 : 0), y = CY + oy * RY + (animado ? Math.cos(t * 0.11 + i * 2) * RY * 0.06 : 0);
      const r = Math.min(RX, RY) * raio * (0.95 + 0.06 * Math.sin(t * 0.3 + i * 1.7) * (animado ? 1 : 0));
      const g = ctx.createRadialGradient(x, y, 0, x, y, r);
      g.addColorStop(0, rgba(c, 0.2 + 0.05 * resp)); g.addColorStop(0.5, rgba(c, 0.09)); g.addColorStop(1, rgba(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(x, y, r * (RX / Math.min(RX, RY)) * 0.9, r * (RY / Math.min(RX, RY)) * 0.75, i * 0.6, 0, Math.PI * 2); ctx.fill();
    });
    ctx.globalCompositeOperation = "source-over";

    // filamentos e neurônios de fundo (discretos, com profundidade)
    const pos = fundo.map((p) => posFundo(p, animado ? t : 0));
    ctx.lineWidth = 0.7;
    for (const [i, j] of filamentos) {
      const a = pos[i], b = pos[j], z = (fundo[i].z + fundo[j].z) / 2;
      ctx.strokeStyle = `rgba(120,140,240,${0.07 + z * 0.16})`;
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.quadraticCurveTo((a[0] + b[0]) / 2 + (z - 0.5) * 12, (a[1] + b[1]) / 2 - (z - 0.5) * 12, b[0], b[1]); ctx.stroke();
    }
    fundo.forEach((p, i) => {
      const pisca = animado ? 0.5 + 0.5 * Math.sin(t * 1.3 + p.fase) : 0.6;
      const a = 0.25 + p.z * 0.5 * pisca;
      if (p.nucleo) {
        const g = ctx.createRadialGradient(pos[i][0], pos[i][1], 0, pos[i][0], pos[i][1], p.r * 4);
        g.addColorStop(0, `rgba(185,170,255,${0.35 * a})`); g.addColorStop(1, "rgba(185,170,255,0)");
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(pos[i][0], pos[i][1], p.r * 4, 0, 6.283); ctx.fill();
      }
      ctx.fillStyle = p.nucleo ? `rgba(215,205,255,${Math.min(0.9, a + 0.2)})` : `rgba(160,178,255,${a})`;
      ctx.beginPath(); ctx.arc(pos[i][0], pos[i][1], p.r * (0.7 + p.z * 0.6), 0, 6.283); ctx.fill();
    });

    // ligações dos nós da tarefa com a nuvem e arestas entre etapas
    for (const id in nos) {
      const p = nos[id]; if (!p.ligacoes) continue;
      ctx.strokeStyle = rgba(corAg(p.n.agente), 0.12); ctx.lineWidth = 0.8;
      for (const j of p.ligacoes) { const q = pos[j]; ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q[0], q[1]); ctx.stroke(); }
    }
    for (const a of arestas) {
      const alvo = nos[a.para] && nos[a.para].n, orig = nos[a.de] && nos[a.de].n;
      const vivo = alvo && alvo.estado === "em_execucao";
      const feito = orig && orig.estado === "concluido" && alvo && alvo.estado !== "na_fila";
      ctx.lineWidth = vivo ? 2.2 : 1.6;
      ctx.strokeStyle = vivo ? rgba(corAg(alvo.agente), 0.75) : feito ? "rgba(61,220,132,0.45)" : "rgba(110,125,170,0.35)";
      if (vivo && animado) { ctx.setLineDash([6, 8]); ctx.lineDashOffset = -t * 30; }
      ctx.beginPath(); a.pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke();
      ctx.setLineDash([]);
    }

    // halos dos nós (cor do agente) — o anel com a cor do estado fica no SVG, legível
    const r = raioNo();
    for (const id in nos) {
      const p = nos[id], c = corAg(p.n.agente);
      const rodando = p.n.estado === "em_execucao";
      const k = rodando && animado ? 0.55 + 0.45 * Math.sin(t * 3.2) : 0.35;
      const g = ctx.createRadialGradient(p.x, p.y, r * 0.6, p.x, p.y, r * (rodando ? 2.6 : 2));
      g.addColorStop(0, rgba(c, (rodando ? 0.45 : 0.22) * (0.6 + k * 0.6))); g.addColorStop(1, rgba(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(p.x, p.y, r * 2.6, 0, 6.283); ctx.fill();
      if (selecionado === id) { ctx.strokeStyle = "rgba(255,255,255,0.5)"; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(p.x, p.y, r + 7, 0, 6.283); ctx.stroke(); }
    }

    // clarões: neurônio de origem acende / destino brilha na chegada
    flashes = flashes.filter((f) => agora - f.t0 < f.dur);
    for (const f of flashes) {
      const p = nos[f.id]; if (!p) continue;
      const k = (agora - f.t0) / f.dur;
      const rr = r * (1 + (animado ? k * 1.6 : 0.6));
      ctx.strokeStyle = rgba(f.cor, (1 - k) * 0.9 * f.forca); ctx.lineWidth = 3 * (1 - k) + 1;
      ctx.beginPath(); ctx.arc(p.x, p.y, rr, 0, 6.283); ctx.stroke();
      const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 1.8);
      g.addColorStop(0, rgba(f.cor, 0.5 * (1 - k) * f.forca)); g.addColorStop(1, rgba(f.cor, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(p.x, p.y, r * 1.8, 0, 6.283); ctx.fill();
    }

    // faíscas com rastro
    const vivos = [];
    for (const p of pulsos) {
      const k = (agora - p.t0) / p.dur;
      if (p.estatico) { // movimento reduzido: o filamento inteiro acende e apaga
        if (k < 1) { ctx.strokeStyle = rgba(p.c2, 0.8 * (1 - k)); ctx.lineWidth = 3; ctx.beginPath(); p.pts.forEach((q, i) => (i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]))); ctx.stroke(); vivos.push(p); }
        continue;
      }
      if (k >= 1) { if (p.destino) flash(p.destino, p.c2, 1); continue; }
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      const cab = ponto(p.pts, e);
      p.rastro.push(cab); if (p.rastro.length > (p.forte ? 16 : 10)) p.rastro.shift();
      const c = mistura(p.c1, p.c2, e), al = p.alfa ?? 1;
      for (let i = 1; i < p.rastro.length; i++) {
        const a = p.rastro[i - 1], b = p.rastro[i], f = i / p.rastro.length;
        ctx.strokeStyle = rgba(c, f * 0.8 * al); ctx.lineWidth = (p.forte ? 3.2 : 1.6) * f;
        ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
      }
      const rr = p.forte ? 9 : 5;
      const g = ctx.createRadialGradient(cab[0], cab[1], 0, cab[0], cab[1], rr);
      g.addColorStop(0, `rgba(255,255,255,${0.95 * al})`); g.addColorStop(0.35, rgba(c, 0.85 * al)); g.addColorStop(1, rgba(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cab[0], cab[1], rr, 0, 6.283); ctx.fill();
      if (p.ramifica && !p.ramificou && e > 0.45) { p.ramificou = true; ramificar(p, cab); }
      vivos.push(p);
    }
    pulsos = vivos;

    if (animado || pulsos.length || flashes.length) acordar();
  }

  function acordar() { if (!raf) raf = requestAnimationFrame(quadro); }

  // ---------------------------------------------------------------- API
  function iniciar(opts) {
    wrap = opts.wrap; canvas = opts.canvas; svg = opts.svg; aoClicar = opts.aoClicar;
    ctx = canvas.getContext("2d");
    new ResizeObserver(() => { recalcular(); acordar(); }).observe(wrap);
    reduzido.addEventListener("change", acordar);
    document.addEventListener("visibilitychange", acordar);
    recalcular(); acordar();
  }
  function definirTarefa(t, sel) { tarefa = t; selecionado = sel; posicionar(); acordar(); }
  function selecionar(id) { selecionado = id; desenharSvg(); acordar(); }
  function emExecucao() { // fluxo contínuo para o nó que está trabalhando
    if (!tarefa || tarefa.status !== "executando") return;
    for (const e of tarefa.edges) { const a = nos[e.para]; if (a && a.n.estado === "em_execucao") pulso(e.de, e.para, { ramifica: false }); }
  }
  setInterval(emExecucao, 2600);
  return { iniciar, definirTarefa, selecionar, pulso };
})();
