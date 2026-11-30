"use strict";
// Mapa do projeto do Selecktus: cérebro anatômico 3D translúcido (canvas 2D, sem bibliotecas).
// Em repouso: neurônios ramificados com faíscas ciano. Ao clicar: a câmera aproxima, a rede decorativa
// esmaece e o painel "Projetos" abre; as pastas reais viram neurônios nomeados ligados à pasta pai.

const Cerebro = (() => {
  const reduzido = window.matchMedia("(prefers-reduced-motion: reduce)");
  const CIANO = [90, 235, 255];
  const LARG_PAINEL = 340;
  const MAX_PASTAS_MAPA = 42;

  let wrap, canvas, ctx, painel, corpoTabela, dpr = 1, W = 0, H = 0, CX = 0, CY = 0, S = 1;
  let sup = null, nSup = 0, neuronios = [], filamentos = [], faiscas = [];
  let yaw = 0, pitch = 0.08, arrasto = null, ultimoArraste = -1e9;
  let trans = 0, transDe = 0, transPara = 0, transT0 = 0, aberto = false, camDe = null, camAlvo = null;
  let arvore = null, pastaRaiz = "", pastasMapa = [], porCaminho = {}, arestasPasta = [], selecionada = null, expandidos = new Set();
  let raf = 0, ultimoQuadro = 0, ultimaFaisca = 0, ultimaFaiscaProj = 0, aoTransicao = () => {}, api = null, toast = () => {};

  // ---------------------------------------------------------------- utilidades
  let semente = 1;
  const rnd = () => ((semente = (semente * 16807) % 2147483647) / 2147483647);
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  const lerp = (a, b, k) => a + (b - a) * k;
  const suave = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);

  // ---------------------------------------------------------------- geometria anatômica
  function gerar() {
    semente = 9091;
    const p = [];
    // cérebro (telencéfalo): dois hemisférios com giros e sulcos; frente em -x, nuca em +x
    for (let i = 0; i < 5600; i++) {
      const u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, q = Math.sqrt(1 - u * u);
      const dx = q * Math.cos(th), dy = u, dz = q * Math.sin(th);
      const g = Math.sin(dx * 11 + 2.2 * Math.sin(dy * 6 + dz * 3)) * Math.cos(dy * 9 + 1.8 * Math.sin(dx * 5 - dz * 4));
      if (g < -0.3 && rnd() < 0.8) continue; // sulcos: menos pontos
      let x = dx, y = dy * 0.72, z = dz * 0.74;
      z += Math.sign(dz) * 0.035;                                   // separação dos hemisférios
      if (dy > 0.1) y -= 0.11 * Math.exp(-(dz * dz) / 0.012);       // fissura longitudinal
      if (y < -0.2) y = -0.2 + (y + 0.2) * 0.5;                     // base achatada
      if (dx < 0.3 && dy < -0.1) y -= 0.12 * (0.3 - dx) * -dy;      // lobo temporal
      if (dx > 0.55) { y *= 0.93; z *= 0.95; }                      // occipital
      const k = 1 + 0.045 * g;
      p.push(x * k, y * k + 0.1, z * k, 0.5 + 0.5 * g, dx, dy, dz);
    }
    // cerebelo (atrás e embaixo), com folhas horizontais
    for (let i = 0; i < 1300; i++) {
      const u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, q = Math.sqrt(1 - u * u);
      const dx = q * Math.cos(th), dy = u, dz = q * Math.sin(th);
      const f = Math.sin(dy * 34 + dx * 5);
      if (f < -0.1 && rnd() < 0.85) continue;
      p.push(0.56 + dx * 0.33, -0.43 + dy * 0.2, dz * 0.52, 0.5 + 0.5 * f, dx, dy, dz);
    }
    // tronco encefálico
    for (let i = 0; i < 420; i++) {
      const tt = rnd(), a = rnd() * Math.PI * 2, rad = 0.12 - 0.035 * tt;
      p.push(0.24 + tt * 0.1 + Math.cos(a) * rad, -0.3 - tt * 0.62, Math.sin(a) * rad, 0.6, Math.cos(a), 0, Math.sin(a));
    }
    sup = new Float32Array(p); nSup = p.length / 7;

    // neurônios pequenos e ramificados dentro do volume
    neuronios = [];
    while (neuronios.length < 300) {
      const x = rnd() * 1.8 - 0.9, y = rnd() * 1.2 - 0.5, z = rnd() * 1.3 - 0.65;
      const dentro = (x / 0.9) ** 2 + ((y - 0.1) / 0.6) ** 2 + (z / 0.66) ** 2 < 1;
      const cereb = ((x - 0.56) / 0.28) ** 2 + ((y + 0.43) / 0.16) ** 2 + (z / 0.44) ** 2 < 1;
      if (!dentro && !cereb) continue;
      const ramos = [];
      const nr = 3 + Math.floor(rnd() * 3);
      for (let r = 0; r < nr; r++) {
        const a = rnd() * Math.PI * 2, b = rnd() * Math.PI - Math.PI / 2, L = 0.025 + rnd() * 0.045;
        const ex = x + Math.cos(a) * Math.cos(b) * L, ey = y + Math.sin(b) * L, ez = z + Math.sin(a) * Math.cos(b) * L;
        ramos.push([x, y, z, ex, ey, ez]);
        const a2 = a + (rnd() - 0.5) * 1.4, L2 = L * 0.6;
        ramos.push([ex, ey, ez, ex + Math.cos(a2) * Math.cos(b) * L2, ey + Math.sin(b + 0.4) * L2, ez + Math.sin(a2) * Math.cos(b) * L2]);
      }
      neuronios.push({ p: [x, y, z], ramos, viz: [], flash: -1e9, nucleo: rnd() < 0.12 });
    }
    filamentos = [];
    neuronios.forEach((n, i) => {
      const perto = neuronios.map((m, j) => [j, (m.p[0] - n.p[0]) ** 2 + (m.p[1] - n.p[1]) ** 2 + (m.p[2] - n.p[2]) ** 2])
        .filter(([j, d]) => j !== i && d < 0.09).sort((a, b) => a[1] - b[1]).slice(0, 3);
      for (const [j] of perto) {
        if (!n.viz.includes(j)) { n.viz.push(j); neuronios[j].viz.push(i); filamentos.push([i, j, curvaFil(n.p, neuronios[j].p)]); }
      }
    });
  }

  function curvaFil(a, b) {
    // filamento levemente curvo em 3D (amostrado)
    const m = [(a[0] + b[0]) / 2 + (rnd() - 0.5) * 0.06, (a[1] + b[1]) / 2 + (rnd() - 0.5) * 0.06, (a[2] + b[2]) / 2 + (rnd() - 0.5) * 0.06];
    const pts = [];
    for (let i = 0; i <= 8; i++) {
      const t = i / 8, u = 1 - t;
      pts.push([u * u * a[0] + 2 * u * t * m[0] + t * t * b[0], u * u * a[1] + 2 * u * t * m[1] + t * t * b[1], u * u * a[2] + 2 * u * t * m[2] + t * t * b[2]]);
    }
    return pts;
  }

  // ---------------------------------------------------------------- câmera
  let cy_ = 1, sy_ = 0, cp_ = 1, sp_ = 0, zoom = 1;
  function camera(agora) {
    let y = yaw;
    if (!reduzido.matches && !arrasto && agora - ultimoArraste > 3500) y += Math.sin(agora / 6500) * 0.16 * (1 - trans); // balanço suave em repouso
    cy_ = Math.cos(y); sy_ = Math.sin(y); cp_ = Math.cos(pitch); sp_ = Math.sin(pitch);
    zoom = 1 + 0.34 * trans;
  }
  function proj(x, y, z) {
    const x1 = x * cy_ + z * sy_, z1 = -x * sy_ + z * cy_;
    const y2 = y * cp_ - z1 * sp_, z2 = y * sp_ + z1 * cp_;
    const s = 3.2 / (3.2 - z2);
    return [CX + x1 * s * S * zoom, CY - y2 * s * S * zoom, z2, s];
  }

  // ---------------------------------------------------------------- faíscas
  function novaFaisca(agora) {
    if (!neuronios.length) return;
    let i = Math.floor(rnd() * neuronios.length);
    const hops = [];
    const n = 2 + Math.floor(rnd() * 4);
    for (let k = 0; k < n; k++) {
      const v = neuronios[i].viz; if (!v.length) break;
      const j = v[Math.floor(rnd() * v.length)];
      const f = filamentos.find((x) => (x[0] === i && x[1] === j) || (x[0] === j && x[1] === i));
      hops.push({ de: i, para: j, pts: f[0] === i ? f[2] : f[2].slice().reverse() });
      i = j;
    }
    if (hops.length) { neuronios[hops[0].de].flash = agora; faiscas.push({ hops, t0: agora, porHop: 420 + rnd() * 260, rastro: [], tipo: "rede" }); }
  }

  function faiscaProjeto(agora) {
    // percorre o caminho raiz → uma pasta folha
    const folhas = pastasMapa.filter((p) => !pastasMapa.some((q) => q.pai === p.caminho) && p.pai !== null);
    if (!folhas.length) return;
    let alvo = folhas[Math.floor(rnd() * folhas.length)];
    const cadeia = [];
    while (alvo && alvo.pai !== null) { cadeia.unshift(alvo); alvo = porCaminho[alvo.pai]; }
    const hops = cadeia.map((c) => ({ pts: (arestasPasta.find((a) => a.filho === c.caminho) || {}).pts, para: c.caminho })).filter((h) => h.pts);
    if (hops.length) faiscas.push({ hops, t0: agora, porHop: 650, rastro: [], tipo: "projeto" });
  }

  // ---------------------------------------------------------------- desenho
  function quadro(agora, forcar) {
    raf = 0;
    const animado = !reduzido.matches && !document.hidden;
    const emTransicao = trans !== transPara;
    if (!forcar && animado && !emTransicao && agora - ultimoQuadro < 30) { acordar(); return; }
    ultimoQuadro = agora;
    avancarTransicao(agora);
    camera(agora);
    const decor = lerp(1, 0.1, trans), casca = lerp(1, 0.85, trans);

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    // halo azul/violeta ao redor do cérebro
    const R = S * zoom;
    let g = ctx.createRadialGradient(CX, CY, R * 0.1, CX, CY, R * 1.35);
    g.addColorStop(0, "rgba(40,80,220,0.22)"); g.addColorStop(0.55, "rgba(60,40,170,0.12)"); g.addColorStop(1, "rgba(20,10,60,0)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);

    ctx.globalCompositeOperation = "lighter";
    // casca translúcida com luz de borda (rim light): pontos em 5 faixas de brilho, poucas trocas de estilo
    const faixas = [[], [], [], [], []], volume = [];
    for (let i = 0; i < nSup; i++) {
      const o = i * 7, q = proj(sup[o], sup[o + 1], sup[o + 2]);
      const nx = sup[o + 4], ny = sup[o + 5], nz = sup[o + 6];
      const nz2 = ny * sp_ + (-nx * sy_ + nz * cy_) * cp_;          // normal na direção da câmera
      const borda = Math.pow(1 - Math.abs(nz2), 1.6);
      const frente = (q[2] + 0.9) / 1.8;
      const b = sup[o + 3] * (0.3 + 0.55 * borda + 0.25 * frente);
      faixas[Math.max(0, Math.min(4, Math.floor(b * 5)))].push(q[0], q[1], q[3]);
      if (i % 3 === 0) volume.push(q[0], q[1], q[3]);
    }
    // volume azul translúcido (dá corpo ao cérebro)
    ctx.fillStyle = rgba([30, 70, 210], 0.045 * casca);
    for (let i = 0; i < volume.length; i += 3) { const s = 5.5 * volume[i + 2] * zoom; ctx.fillRect(volume[i] - s / 2, volume[i + 1] - s / 2, s, s); }
    const corFaixa = [[35, 70, 190], [50, 100, 230], [70, 135, 255], [110, 170, 255], [170, 215, 255]], alfaFaixa = [0.14, 0.24, 0.36, 0.5, 0.68];
    faixas.forEach((f, k) => {
      ctx.fillStyle = rgba(corFaixa[k], alfaFaixa[k] * casca);
      for (let i = 0; i < f.length; i += 3) { const s = (k >= 3 ? 1.5 : 1.2) * f[i + 2] * Math.min(1.4, zoom); ctx.fillRect(f[i], f[i + 1], s, s); }
    });

    // rede decorativa: filamentos, dendritos e corpos dos neurônios
    if (decor > 0.01) {
      ctx.lineWidth = 0.6;
      ctx.strokeStyle = rgba([70, 140, 255], 0.16 * decor);
      ctx.beginPath();
      for (const [, , pts] of filamentos) {
        pts.forEach((p, k) => { const q = proj(p[0], p[1], p[2]); k ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); });
      }
      ctx.stroke();
      ctx.strokeStyle = rgba([120, 180, 255], 0.38 * decor);
      ctx.beginPath();
      for (const n of neuronios) for (const r of n.ramos) { const a = proj(r[0], r[1], r[2]), b = proj(r[3], r[4], r[5]); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); }
      ctx.stroke();
      for (const n of neuronios) {
        const q = proj(n.p[0], n.p[1], n.p[2]);
        const f = Math.max(0, 1 - (agora - n.flash) / 650);
        const tam = (n.nucleo ? 2.4 : 1.6) * q[3];
        ctx.fillStyle = rgba([150, 200, 255], (0.55 + 0.45 * f) * decor);
        ctx.fillRect(q[0] - tam / 2, q[1] - tam / 2, tam, tam);
        if (f > 0 || n.nucleo) {
          const rr = (n.nucleo ? 7 : 4) + f * 12;
          const gg = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], rr);
          gg.addColorStop(0, rgba(f > 0 ? CIANO : [120, 170, 255], (f > 0 ? 0.9 * f : 0.25) * decor)); gg.addColorStop(1, "rgba(0,0,0,0)");
          ctx.fillStyle = gg; ctx.beginPath(); ctx.arc(q[0], q[1], rr, 0, 6.283); ctx.fill();
        }
      }
    }

    // pastas reais (aparecem com a transição)
    if (trans > 0.02) desenharPastas(agora);

    // faíscas ciano com rastro
    if (animado) {
      if (agora - ultimaFaisca > lerp(260, 900, trans)) { ultimaFaisca = agora; novaFaisca(agora); }
      if (trans > 0.9 && agora - ultimaFaiscaProj > 1100) { ultimaFaiscaProj = agora; faiscaProjeto(agora); }
    }
    const vivas = [];
    for (const f of faiscas) {
      const k = (agora - f.t0) / f.porHop, h = Math.floor(k);
      if (h >= f.hops.length) continue;
      const hop = f.hops[h], fr = k - h, pts = hop.pts;
      const idx = fr * (pts.length - 1), i0 = Math.floor(idx), r = idx - i0, a = pts[i0], b = pts[Math.min(i0 + 1, pts.length - 1)];
      const q = proj(lerp(a[0], b[0], r), lerp(a[1], b[1], r), lerp(a[2], b[2], r));
      if (f.hopAtual !== h) { // chegou a um neurônio: ele acende
        if (f.hopAtual != null) { const ant = f.hops[f.hopAtual]; if (f.tipo === "rede") neuronios[ant.para].flash = agora; else if (porCaminho[ant.para]) porCaminho[ant.para].flash = agora; }
        f.hopAtual = h;
      }
      if (h === f.hops.length - 1 && fr > 0.97) { if (f.tipo === "rede") neuronios[hop.para].flash = agora; else if (porCaminho[hop.para]) porCaminho[hop.para].flash = agora; }
      f.rastro.push([q[0], q[1]]); if (f.rastro.length > 12) f.rastro.shift();
      const al = f.tipo === "rede" ? decor : trans;
      for (let i = 1; i < f.rastro.length; i++) {
        const p0 = f.rastro[i - 1], p1 = f.rastro[i], w = i / f.rastro.length;
        ctx.strokeStyle = rgba(CIANO, 0.8 * w * al); ctx.lineWidth = 2.4 * w;
        ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.stroke();
      }
      const gg = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], 8);
      gg.addColorStop(0, rgba([235, 255, 255], 0.95 * al)); gg.addColorStop(0.35, rgba(CIANO, 0.8 * al)); gg.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = gg; ctx.beginPath(); ctx.arc(q[0], q[1], 8, 0, 6.283); ctx.fill();
      vivas.push(f);
    }
    faiscas = vivas;
    ctx.globalCompositeOperation = "source-over";
    if (trans > 0.02) desenharRotulos();

    if (animado || trans !== transPara || arrasto) acordar();
  }

  // ---------------------------------------------------------------- pastas no mapa
  function montarMapa() {
    pastasMapa = []; porCaminho = {}; arestasPasta = [];
    if (!arvore) return;
    // até MAX_PASTAS_MAPA pastas, por nível (largura primeiro), até 3 níveis abaixo da raiz
    const fila = [{ n: arvore, d: 0, pai: null }];
    while (fila.length && pastasMapa.length < MAX_PASTAS_MAPA) {
      const { n, d, pai } = fila.shift();
      const p = { caminho: n.caminho, nome: n.nome, d, pai, flash: -1e9 };
      pastasMapa.push(p); porCaminho[p.caminho] = p;
      if (d < 3) for (const f of n.filhos || []) if (f.tipo === "pasta") fila.push({ n: f, d: d + 1, pai: n.caminho });
    }
    // layout em árvore: folhas espaçadas na vertical, pais na média dos filhos
    const filhos = (c) => pastasMapa.filter((p) => p.pai === c);
    const maxD = Math.max(1, ...pastasMapa.map((p) => p.d));
    let folha = 0;
    const totalFolhas = pastasMapa.filter((p) => !filhos(p.caminho).length).length || 1;
    (function y(p) {
      const fs = filhos(p.caminho);
      if (!fs.length) p.yy = 0.4 - ((folha++ + 0.5) / totalFolhas) * 0.8;
      else { fs.forEach(y); p.yy = fs.reduce((s, f) => s + f.yy, 0) / fs.length; }
    })(pastasMapa[0]);
    for (const p of pastasMapa) {
      const x = -0.62 + (p.d / maxD) * 1.15;
      p.p3 = [x, p.yy + 0.08, 0.3 - 0.06 * Math.abs(p.yy)];
    }
    for (const p of pastasMapa) {
      if (p.pai === null) continue;
      const a = porCaminho[p.pai].p3, b = p.p3, m = [a[0] + (b[0] - a[0]) * 0.55, b[1], (a[2] + b[2]) / 2 + 0.08];
      const pts = [];
      for (let i = 0; i <= 18; i++) { const t = i / 18, u = 1 - t; pts.push([u * u * a[0] + 2 * u * t * m[0] + t * t * b[0], u * u * a[1] + 2 * u * t * m[1] + t * t * b[1], u * u * a[2] + 2 * u * t * m[2] + t * t * b[2]]); }
      arestasPasta.push({ pai: p.pai, filho: p.caminho, pts });
    }
  }

  function noDestacado() {
    // a pasta selecionada (ou o ancestral mais próximo que aparece no mapa)
    let c = selecionada;
    while (c != null && !porCaminho[c]) c = c.includes("/") ? c.slice(0, c.lastIndexOf("/")) : (c === "" ? null : "");
    return c;
  }

  function caminhoAteRaiz(c) { const s = new Set(); while (c != null && porCaminho[c]) { s.add(c); c = porCaminho[c].pai; } return s; }

  function desenharPastas(agora) {
    const dest = noDestacado(), trilha = caminhoAteRaiz(dest);
    for (const a of arestasPasta) {
      const forte = trilha.has(a.filho);
      ctx.beginPath(); a.pts.forEach((p, i) => { const q = proj(p[0], p[1], p[2]); i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); });
      ctx.strokeStyle = rgba(CIANO, (forte ? 0.28 : 0.12) * trans); ctx.lineWidth = forte ? 7 : 5; ctx.stroke();
      ctx.strokeStyle = rgba(CIANO, (forte ? 0.95 : 0.55) * trans); ctx.lineWidth = forte ? 2.4 : 1.4; ctx.stroke();
    }
    for (const p of pastasMapa) {
      const q = proj(...p.p3); p.q = q;
      const sel = p.caminho === dest, f = Math.max(0, 1 - (agora - p.flash) / 700);
      const rr = (sel ? 22 : 12) + f * 10;
      const g = ctx.createRadialGradient(q[0], q[1], 0, q[0], q[1], rr);
      g.addColorStop(0, rgba(sel ? [200, 250, 255] : CIANO, (sel ? 0.9 : 0.6 + 0.4 * f) * trans)); g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(q[0], q[1], rr, 0, 6.283); ctx.fill();
      ctx.fillStyle = rgba([230, 252, 255], trans); ctx.beginPath(); ctx.arc(q[0], q[1], sel ? 5.5 : 3.6, 0, 6.283); ctx.fill();
      if (sel) { ctx.strokeStyle = rgba([220, 250, 255], 0.85 * trans); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(q[0], q[1], 11, 0, 6.283); ctx.stroke(); }
    }
  }

  function desenharRotulos() {
    const a = Math.max(0, (trans - 0.45) / 0.55);
    if (a <= 0) return;
    const dest = noDestacado();
    ctx.textBaseline = "middle"; ctx.lineJoin = "round";
    for (const p of pastasMapa) {
      if (!p.q) continue;
      const raiz = p.pai === null, sel = p.caminho === dest;
      ctx.font = `${raiz || sel ? 700 : 600} ${raiz ? 15 : 13}px "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif`;
      const tx = p.q[0] + (raiz ? 12 : 10), ty = p.q[1] - (raiz ? 14 : 12);
      const nome = p.nome.length > 22 ? p.nome.slice(0, 21) + "…" : p.nome;
      ctx.strokeStyle = `rgba(4,7,20,${0.85 * a})`; ctx.lineWidth = 4; ctx.strokeText(nome, tx, ty);
      ctx.fillStyle = sel ? `rgba(210,250,255,${a})` : `rgba(235,242,255,${0.92 * a})`; ctx.fillText(nome, tx, ty);
    }
  }

  // ---------------------------------------------------------------- transição
  function avancarTransicao(agora) {
    if (trans === transPara) return;
    const dur = reduzido.matches ? 1 : 950;
    const k = Math.min(1, (agora - transT0) / dur);
    trans = lerp(transDe, transPara, suave(k));
    if (k >= 1) trans = transPara;
    if (camDe) { // ao abrir, a câmera volta suavemente à vista lateral (árvore legível)
      yaw = lerp(camDe.yaw, camAlvo.yaw, suave(k)); pitch = lerp(camDe.pitch, camAlvo.pitch, suave(k));
      if (k >= 1) camDe = null;
    }
    painel.style.width = (trans * LARG_PAINEL).toFixed(1) + "px";
    painel.style.opacity = Math.min(1, trans * 1.6).toFixed(3);
    aoTransicao(trans);
  }
  function irPara(alvo) {
    transDe = trans; transPara = alvo; transT0 = performance.now();
    if (alvo === 1) { camDe = { yaw, pitch }; camAlvo = { yaw: Math.round(yaw / (Math.PI * 2)) * Math.PI * 2, pitch: 0.08 }; }
    else camDe = null;
    painel.hidden = false;
    painel.setAttribute("aria-hidden", alvo ? "false" : "true");
    acordar();
  }

  async function abrir() {
    if (aberto && transPara === 1) return;
    try {
      const r = await api("/api/arvore");
      arvore = r.arvore; pastaRaiz = r.pasta;
    } catch { return; }
    aberto = true;
    if (!expandidos.size) { expandidos.add(""); for (const f of arvore.filhos || []) if (f.tipo === "pasta") expandidos.add(f.caminho); }
    if (selecionada == null || !existe(selecionada)) selecionada = "";
    montarMapa(); renderTabela(); irPara(1);
    setTimeout(() => { const s = corpoTabela.querySelector(".sel"); if (s) s.focus({ preventScroll: true }); }, 50);
  }
  function fechar() { aberto = false; irPara(0); }
  async function recarregar() {
    if (!aberto) { arvore = null; expandidos.clear(); selecionada = null; return; }
    expandidos.clear(); selecionada = null; arvore = null; aberto = false; await abrir();
  }
  function existe(c) { let ok = false; (function v(n) { if (n.caminho === c) ok = true; (n.filhos || []).forEach(v); })(arvore); return ok; }

  // ---------------------------------------------------------------- tabela "Projetos"
  const TIPOS = { py: "Python", js: "JavaScript", mjs: "JavaScript", ts: "TypeScript", tsx: "TypeScript", jsx: "JavaScript", md: "Markdown",
    json: "JSON", lua: "Lua", luau: "Luau", html: "HTML", css: "CSS", txt: "Texto", toml: "TOML", yml: "YAML", yaml: "YAML",
    blend: "Blender", rbxl: "Roblox", rbxlx: "Roblox", rbxm: "Roblox", png: "Imagem", jpg: "Imagem", jpeg: "Imagem", svg: "SVG",
    webp: "Imagem", fbx: "Modelo 3D", obj: "Modelo 3D", ps1: "PowerShell", cmd: "Script", bat: "Script", exe: "Executável", ico: "Ícone" };
  function tipoDe(n) {
    if (n.tipo === "pasta") return n.caminho === "" ? "Pasta (projeto)" : "Pasta";
    const ext = n.nome.includes(".") ? n.nome.split(".").pop().toLowerCase() : "";
    return TIPOS[ext] ? `Arquivo (${TIPOS[ext]})` : "Arquivo";
  }
  const SVGNS = "http://www.w3.org/2000/svg";
  function icone(tipo) {
    const s = document.createElementNS(SVGNS, "svg"); s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("class", "ico ico-" + tipo); s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS(SVGNS, "path");
    p.setAttribute("d", tipo === "pasta" ? "M1.5 4.5v8h13v-6.5H7.5L6 4.5z" : "M3.5 1.5h6l3 3v10h-9z M9.5 1.5v3h3");
    s.append(p); return s;
  }
  function renderTabela() {
    corpoTabela.replaceChildren();
    if (!arvore) return;
    (function linha(n, d) {
      const pasta = n.tipo === "pasta", temFilhos = pasta && (n.filhos || []).length > 0, aberta = expandidos.has(n.caminho);
      const tr = document.createElement("div");
      tr.className = "proj-linha" + (n.caminho === selecionada ? " sel" : "");
      tr.setAttribute("role", "treeitem"); tr.tabIndex = n.caminho === selecionada ? 0 : -1;
      if (temFilhos) tr.setAttribute("aria-expanded", String(aberta));
      tr.dataset.caminho = n.caminho;
      const nome = document.createElement("span"); nome.className = "proj-nome"; nome.style.paddingLeft = 6 + d * 16 + "px";
      const chev = document.createElement("button"); chev.className = "chev"; chev.type = "button"; chev.tabIndex = -1;
      chev.textContent = temFilhos ? (aberta ? "▾" : "▸") : ""; chev.disabled = !temFilhos;
      chev.setAttribute("aria-label", aberta ? "Recolher" : "Expandir");
      chev.addEventListener("click", (e) => { e.stopPropagation(); alternar(n.caminho); });
      const txt = document.createElement("span"); txt.textContent = n.nome; txt.title = n.caminho || pastaRaiz;
      nome.append(chev, icone(pasta ? "pasta" : "arquivo"), txt);
      const tipo = document.createElement("span"); tipo.className = "proj-tipo"; tipo.textContent = tipoDe(n);
      tr.append(nome, tipo);
      tr.addEventListener("click", () => selecionar(n.caminho, false));
      tr.addEventListener("dblclick", () => { if (temFilhos) alternar(n.caminho); });
      corpoTabela.append(tr);
      if (pasta && aberta) {
        for (const f of n.filhos || []) linha(f, d + 1);
        if (n.truncado) { const m = document.createElement("div"); m.className = "proj-mais"; m.style.paddingLeft = 28 + (d + 1) * 16 + "px"; m.textContent = "… (lista resumida)"; corpoTabela.append(m); }
      }
    })(arvore, 0);
  }
  function alternar(c) { expandidos.has(c) ? expandidos.delete(c) : expandidos.add(c); renderTabela(); }
  function selecionar(c, rolar) {
    selecionada = c;
    // expande os ancestrais para a linha aparecer
    let a = c; while (a) { a = a.includes("/") ? a.slice(0, a.lastIndexOf("/")) : ""; expandidos.add(a); if (a === "") break; }
    renderTabela();
    const linha = [...corpoTabela.children].find((e) => e.dataset && e.dataset.caminho === c);
    if (linha) { linha.focus({ preventScroll: true }); if (rolar) linha.scrollIntoView({ block: "nearest", behavior: reduzido.matches ? "auto" : "smooth" }); }
    const d = noDestacado(); if (porCaminho[d]) porCaminho[d].flash = performance.now();
    acordar();
  }
  function teclado(e) {
    const linhas = [...corpoTabela.querySelectorAll(".proj-linha")];
    const i = linhas.findIndex((l) => l.dataset.caminho === selecionada);
    if (e.key === "ArrowDown" && i < linhas.length - 1) { e.preventDefault(); selecionar(linhas[i + 1].dataset.caminho, true); }
    else if (e.key === "ArrowUp" && i > 0) { e.preventDefault(); selecionar(linhas[i - 1].dataset.caminho, true); }
    else if (e.key === "ArrowRight" && selecionada != null && !expandidos.has(selecionada)) { e.preventDefault(); alternar(selecionada); }
    else if (e.key === "ArrowLeft" && selecionada != null && expandidos.has(selecionada)) { e.preventDefault(); alternar(selecionada); }
  }

  // ---------------------------------------------------------------- interação: arrastar gira, clicar abre/seleciona
  function dentroDoCerebro(x, y) {
    const R = S * zoom, dx = (x - CX) / (R * 1.08), dy = (y - CY) / (R * 0.85);
    return dx * dx + dy * dy < 1;
  }
  function pastaEm(x, y) {
    let melhor = null, dist = 16;
    for (const p of pastasMapa) { if (!p.q) continue; const d = Math.hypot(p.q[0] - x, p.q[1] - y); if (d < dist) { dist = d; melhor = p; } }
    return melhor;
  }
  function ligarPonteiro() {
    wrap.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest(".no, .mapa-ctrl")) return;
      arrasto = { x: e.clientX, y: e.clientY, yaw, pitch, moveu: false };
      wrap.setPointerCapture(e.pointerId);
    });
    wrap.addEventListener("pointermove", (e) => {
      const r = wrap.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      if (!arrasto) { wrap.style.cursor = trans > 0.8 && pastaEm(x, y) ? "pointer" : (dentroDoCerebro(x, y) ? "grab" : ""); return; }
      const dx = e.clientX - arrasto.x, dy = e.clientY - arrasto.y;
      if (Math.abs(dx) + Math.abs(dy) > 4) arrasto.moveu = true;
      yaw = arrasto.yaw + dx * 0.009;
      if (transPara === 1 && camAlvo) yaw = Math.max(camAlvo.yaw - 0.75, Math.min(camAlvo.yaw + 0.75, yaw)); // no mapa, giro limitado para os nomes não se sobreporem
      pitch = Math.max(-0.7, Math.min(0.7, arrasto.pitch + dy * 0.007));
      ultimoArraste = performance.now(); wrap.style.cursor = "grabbing"; acordar();
    });
    const fim = (e) => {
      if (!arrasto) return;
      const a = arrasto; arrasto = null; ultimoArraste = performance.now(); wrap.style.cursor = "";
      if (a.moveu) return;
      const r = wrap.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      if (trans > 0.8) { const p = pastaEm(x, y); if (p) selecionar(p.caminho, true); }
      else if (dentroDoCerebro(x, y)) abrir();
    };
    wrap.addEventListener("pointerup", fim);
    wrap.addEventListener("pointercancel", () => { arrasto = null; });
  }

  // ---------------------------------------------------------------- tamanho
  function recalcular() {
    const box = wrap.getBoundingClientRect();
    W = Math.max(200, box.width); H = Math.max(200, box.height);
    dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    canvas.style.width = W + "px"; canvas.style.height = H + "px";
    S = Math.min(W * 0.4, H * 0.58); CX = W / 2; CY = H * 0.5;
  }

  function acordar() { if (!raf) raf = requestAnimationFrame(quadro); }

  // ---------------------------------------------------------------- API
  function iniciar(opts) {
    wrap = opts.wrap; canvas = opts.canvas; painel = opts.painel; corpoTabela = opts.tabela;
    aoTransicao = opts.aoTransicao || aoTransicao; api = opts.api; toast = opts.toast || toast;
    ctx = canvas.getContext("2d");
    gerar();
    // redesenha na hora: mudar o tamanho do canvas apaga o quadro atual
    new ResizeObserver(() => { recalcular(); if (raf) { cancelAnimationFrame(raf); raf = 0; } quadro(performance.now(), true); }).observe(wrap);
    reduzido.addEventListener("change", acordar);
    document.addEventListener("visibilitychange", acordar);
    corpoTabela.addEventListener("keydown", teclado);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && transPara === 1 && !document.querySelector(".gaveta:not([hidden])")) fechar(); });
    ligarPonteiro();
    recalcular(); acordar();
  }
  function reiniciarVista() { yaw = 0; pitch = 0.08; ultimoArraste = performance.now(); acordar(); }
  function alternarProjeto() { transPara === 1 ? fechar() : abrir(); }
  return { iniciar, abrir, fechar, recarregar, reiniciarVista, alternarProjeto, selecionar: (c) => selecionar(c, true), estaAberto: () => transPara === 1, centro: () => ({ CX, CY, S }) };
})();
