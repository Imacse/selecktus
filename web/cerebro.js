"use strict";
// Mapa do projeto do Selecktus: cérebro anatômico 3D translúcido (canvas 2D, sem bibliotecas).
// Em repouso: neurônios ramificados em várias profundidades com faíscas ciano. Ao clicar: a câmera aproxima,
// a rede decorativa esmaece e o painel "Projetos" abre; as pastas reais viram neurônios nomeados.
//
// Desempenho: toda a geometria (casca, neurônios, dendritos e filamentos) fica num único buffer de vértices
// projetado uma vez por quadro, sem alocações; objetos semelhantes são desenhados num só caminho; brilhos
// usam sprites pré-renderizados; o número de faíscas simultâneas é limitado; a animação pausa quando o mapa
// está oculto ou a janela minimizada; "Modo leve" reduz brilho, névoa, resolução e pulsos.

const Cerebro = (() => {
  const reduzido = window.matchMedia("(prefers-reduced-motion: reduce)");
  const CIANO = [90, 235, 255];
  const LARG_PAINEL = 340;
  const MAX_PASTAS_MAPA = 42;
  const N_NEURONIOS = 650, AMOSTRAS_FIL = 6;

  let wrap, canvas, ctx, painel, corpoTabela, dpr = 1, W = 0, H = 0, CX = 0, CY = 0, S = 1;
  let yaw = 0, pitch = 0.08, arrasto = null, ultimoArraste = -1e9;
  let trans = 0, transDe = 0, transPara = 0, transT0 = 0, aberto = false, camDe = null, camAlvo = null;
  let arvore = null, pastaRaiz = "", pastasMapa = [], porCaminho = {}, arestasPasta = [], selecionada = null, expandidos = new Set();
  let raf = 0, ultimoQuadro = 0, ultimaFaisca = 0, ultimaFaiscaProj = 0, aoTransicao = () => {}, api = null, toast = () => {};
  let visivel = true, leve = false, faiscas = [];

  // geometria compartilhada
  let V = null, P = null, nV = 0;                 // vértices 3D (x,y,z) e projetados (x,y,z,escala)
  let supIni = 0, supN = 0, supB = null, supNor = null, supVioleta = null;
  let neuronios = [], dendIni = 0, dendN = 0, filamentos = [], neuFlash = null;
  let filD = null, denD = null, neuD = null;       // índices por profundidade (reaproveitados a cada quadro)
  let baldes = null;                               // índices por faixa de brilho (reaproveitados)
  const sprites = {};

  // ---------------------------------------------------------------- utilidades
  let semente = 1;
  const rnd = () => ((semente = (semente * 16807) % 2147483647) / 2147483647);
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  const lerp = (a, b, k) => a + (b - a) * k;
  const suave = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);

  function sprite(cor, centro = [255, 255, 255], tam = 64) {
    const c = document.createElement("canvas"); c.width = c.height = tam;
    const g = c.getContext("2d"), r = tam / 2, gr = g.createRadialGradient(r, r, 0, r, r, r);
    gr.addColorStop(0, rgba(centro, 1)); gr.addColorStop(0.25, rgba(cor, 0.85)); gr.addColorStop(1, rgba(cor, 0));
    g.fillStyle = gr; g.fillRect(0, 0, tam, tam); return c;
  }
  function criarSprites() {
    sprites.ciano = sprite(CIANO, [235, 255, 255]);
    sprites.azul = sprite([120, 170, 255], [200, 225, 255]);
    sprites.no = sprite(CIANO, [210, 250, 255]);
    const h = document.createElement("canvas"); h.width = h.height = 256;
    const g = h.getContext("2d"), gr = g.createRadialGradient(128, 128, 10, 128, 128, 128);
    gr.addColorStop(0, "rgba(40,80,220,0.24)"); gr.addColorStop(0.5, "rgba(70,40,180,0.13)"); gr.addColorStop(0.8, "rgba(60,30,140,0.05)"); gr.addColorStop(1, "rgba(20,10,60,0)");
    g.fillStyle = gr; g.fillRect(0, 0, 256, 256); sprites.halo = h;
  }

  // ---------------------------------------------------------------- geometria anatômica
  function gerar() {
    semente = 9091;
    const v = [], brilho = [], normal = [], violeta = [];
    const add = (x, y, z) => { v.push(x, y, z); return v.length / 3 - 1; };
    // casca: telencéfalo (dois hemisférios com giros e sulcos), frente em -x, nuca em +x
    for (let i = 0; i < 6200; i++) {
      const u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, q = Math.sqrt(1 - u * u);
      const dx = q * Math.cos(th), dy = u, dz = q * Math.sin(th);
      const g = Math.sin(dx * 11 + 2.2 * Math.sin(dy * 6 + dz * 3)) * Math.cos(dy * 9 + 1.8 * Math.sin(dx * 5 - dz * 4));
      if (g < -0.3 && rnd() < 0.8) continue;
      let x = dx, y = dy * 0.72, z = dz * 0.74;
      z += Math.sign(dz) * 0.035;
      if (dy > 0.1) y -= 0.11 * Math.exp(-(dz * dz) / 0.012);
      if (y < -0.2) y = -0.2 + (y + 0.2) * 0.5;
      if (dx < 0.3 && dy < -0.1) y -= 0.12 * (0.3 - dx) * -dy;
      if (dx > 0.55) { y *= 0.93; z *= 0.95; }
      const k = 1 + 0.045 * g;
      add(x * k, y * k + 0.1, z * k); brilho.push(0.5 + 0.5 * g); normal.push(dx, dy, dz); violeta.push(rnd() < 0.11 ? 1 : 0);
    }
    for (let i = 0; i < 1400; i++) { // cerebelo com folhas
      const u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, q = Math.sqrt(1 - u * u);
      const dx = q * Math.cos(th), dy = u, dz = q * Math.sin(th), f = Math.sin(dy * 34 + dx * 5);
      if (f < -0.1 && rnd() < 0.85) continue;
      add(0.56 + dx * 0.33, -0.43 + dy * 0.2, dz * 0.52); brilho.push(0.5 + 0.5 * f); normal.push(dx, dy, dz); violeta.push(rnd() < 0.18 ? 1 : 0);
    }
    for (let i = 0; i < 420; i++) { // tronco encefálico
      const tt = rnd(), a = rnd() * Math.PI * 2, rad = 0.12 - 0.035 * tt;
      add(0.24 + tt * 0.1 + Math.cos(a) * rad, -0.3 - tt * 0.62, Math.sin(a) * rad); brilho.push(0.6); normal.push(Math.cos(a), 0, Math.sin(a)); violeta.push(rnd() < 0.2 ? 1 : 0);
    }
    supIni = 0; supN = v.length / 3;
    supB = new Float32Array(brilho); supNor = new Float32Array(normal); supVioleta = new Uint8Array(violeta);

    // neurônios em várias profundidades (centro do volume até perto da casca)
    neuronios = [];
    const centros = [];
    while (centros.length < N_NEURONIOS) {
      const x = rnd() * 1.8 - 0.9, y = rnd() * 1.2 - 0.5, z = rnd() * 1.3 - 0.65;
      const dentro = (x / 0.9) ** 2 + ((y - 0.1) / 0.6) ** 2 + (z / 0.66) ** 2 < 1;
      const cereb = ((x - 0.56) / 0.28) ** 2 + ((y + 0.43) / 0.16) ** 2 + (z / 0.44) ** 2 < 1;
      if (dentro || cereb) centros.push([x, y, z]);
    }
    for (const c of centros) neuronios.push({ v: add(c[0], c[1], c[2]), p: c, viz: [], nucleo: rnd() < 0.1 });
    // dendritos: pares de vértices consecutivos (um único caminho por faixa de profundidade)
    dendIni = v.length / 3;
    for (const n of neuronios) {
      const [x, y, z] = n.p, nr = 3 + Math.floor(rnd() * 3);
      for (let r = 0; r < nr; r++) {
        const a = rnd() * Math.PI * 2, b = rnd() * Math.PI - Math.PI / 2, L = 0.02 + rnd() * 0.04;
        const ex = x + Math.cos(a) * Math.cos(b) * L, ey = y + Math.sin(b) * L, ez = z + Math.sin(a) * Math.cos(b) * L;
        add(x, y, z); add(ex, ey, ez);
        const a2 = a + (rnd() - 0.5) * 1.4, L2 = L * 0.6;
        add(ex, ey, ez); add(ex + Math.cos(a2) * Math.cos(b) * L2, ey + Math.sin(b + 0.4) * L2, ez + Math.sin(a2) * Math.cos(b) * L2);
      }
    }
    dendN = v.length / 3 - dendIni;
    // filamentos entre vizinhos próximos (amostras consecutivas no buffer)
    filamentos = [];
    neuronios.forEach((n, i) => {
      const perto = [];
      for (let j = 0; j < neuronios.length; j++) {
        if (j === i) continue;
        const m = neuronios[j].p, d = (m[0] - n.p[0]) ** 2 + (m[1] - n.p[1]) ** 2 + (m[2] - n.p[2]) ** 2;
        if (d < 0.05) perto.push([j, d]);
      }
      perto.sort((a, b) => a[1] - b[1]);
      for (const [j] of perto.slice(0, 3)) {
        if (n.viz.includes(j)) continue;
        n.viz.push(j); neuronios[j].viz.push(i);
        const a = n.p, b = neuronios[j].p;
        const m = [(a[0] + b[0]) / 2 + (rnd() - 0.5) * 0.05, (a[1] + b[1]) / 2 + (rnd() - 0.5) * 0.05, (a[2] + b[2]) / 2 + (rnd() - 0.5) * 0.05];
        const base = v.length / 3;
        for (let k = 0; k < AMOSTRAS_FIL; k++) {
          const t = k / (AMOSTRAS_FIL - 1), u = 1 - t;
          add(u * u * a[0] + 2 * u * t * m[0] + t * t * b[0], u * u * a[1] + 2 * u * t * m[1] + t * t * b[1], u * u * a[2] + 2 * u * t * m[2] + t * t * b[2]);
        }
        filamentos.push({ i, j, base });
      }
    });
    V = new Float32Array(v); nV = v.length / 3; P = new Float32Array(nV * 4);
    neuFlash = new Float64Array(neuronios.length).fill(-1e9);
    baldes = Array.from({ length: 6 }, () => new Int32Array(supN));
    filD = Array.from({ length: 3 }, () => new Int32Array(filamentos.length));
    denD = Array.from({ length: 3 }, () => new Int32Array(dendN >> 1));
    neuD = Array.from({ length: 3 }, () => new Int32Array(neuronios.length));
  }

  // ---------------------------------------------------------------- câmera e projeção (uma vez por quadro)
  let cy_ = 1, sy_ = 0, cp_ = 1, sp_ = 0, zoom = 1;
  function camera(agora) {
    let y = yaw;
    if (!reduzido.matches && !arrasto && agora - ultimoArraste > 3500) y += Math.sin(agora / 6500) * 0.16 * (1 - trans);
    cy_ = Math.cos(y); sy_ = Math.sin(y); cp_ = Math.cos(pitch); sp_ = Math.sin(pitch);
    zoom = 1 + 0.34 * trans;
  }
  function projetarTudo() {
    const k = S * zoom;
    for (let i = 0, o = 0, q = 0; i < nV; i++, o += 3, q += 4) {
      const x = V[o], y = V[o + 1], z = V[o + 2];
      const x1 = x * cy_ + z * sy_, z1 = -x * sy_ + z * cy_;
      const y2 = y * cp_ - z1 * sp_, z2 = y * sp_ + z1 * cp_;
      const s = 3.2 / (3.2 - z2);
      P[q] = CX + x1 * s * k; P[q + 1] = CY - y2 * s * k; P[q + 2] = z2; P[q + 3] = s;
    }
  }
  function proj(x, y, z) { // para poucos pontos (pastas do projeto)
    const x1 = x * cy_ + z * sy_, z1 = -x * sy_ + z * cy_;
    const y2 = y * cp_ - z1 * sp_, z2 = y * sp_ + z1 * cp_;
    const s = 3.2 / (3.2 - z2);
    return [CX + x1 * s * S * zoom, CY - y2 * s * S * zoom, z2, s];
  }

  // ---------------------------------------------------------------- faíscas (limitadas)
  function maxFaiscas() { return leve ? 3 : 8; }
  function novaFaisca(agora) {
    if (!neuronios.length || faiscas.length >= maxFaiscas()) return;
    let i = Math.floor(rnd() * neuronios.length);
    const hops = [];
    const n = 2 + Math.floor(rnd() * 4);
    for (let k = 0; k < n; k++) {
      const viz = neuronios[i].viz; if (!viz.length) break;
      const j = viz[Math.floor(rnd() * viz.length)];
      const f = filamentos.find((x) => (x.i === i && x.j === j) || (x.i === j && x.j === i));
      hops.push({ para: j, base: f.base, inv: f.i !== i });
      i = j;
    }
    if (hops.length) faiscas.push({ hops, t0: agora, porHop: 420 + rnd() * 260, rastro: [], tipo: "rede", origem: hops.length ? null : 0 });
  }
  function faiscaProjeto(agora) {
    if (faiscas.length >= maxFaiscas() + 2) return;
    const folhas = pastasMapa.filter((p) => !pastasMapa.some((q) => q.pai === p.caminho) && p.pai !== null);
    if (!folhas.length) return;
    let alvo = folhas[Math.floor(rnd() * folhas.length)];
    const cadeia = [];
    while (alvo && alvo.pai !== null) { cadeia.unshift(alvo); alvo = porCaminho[alvo.pai]; }
    const hops = cadeia.map((c) => ({ pts: (arestasPasta.find((a) => a.filho === c.caminho) || {}).pts, para: c.caminho })).filter((h) => h.pts);
    if (hops.length) faiscas.push({ hops, t0: agora, porHop: 650, rastro: [], tipo: "projeto" });
  }
  function posFaisca(hop, fr) {
    if (hop.pts) { // aresta de pasta (3D, poucos pontos)
      const pts = hop.pts, idx = fr * (pts.length - 1), i0 = Math.floor(idx), r = idx - i0, a = pts[i0], b = pts[Math.min(i0 + 1, pts.length - 1)];
      const q = proj(lerp(a[0], b[0], r), lerp(a[1], b[1], r), lerp(a[2], b[2], r)); return [q[0], q[1]];
    }
    const idx = (hop.inv ? 1 - fr : fr) * (AMOSTRAS_FIL - 1), i0 = Math.floor(idx), r = idx - i0;
    const a = (hop.base + i0) * 4, b = (hop.base + Math.min(i0 + 1, AMOSTRAS_FIL - 1)) * 4;
    return [lerp(P[a], P[b], r), lerp(P[a + 1], P[b + 1], r)];
  }
  function acender(f, hop, agora) { if (f.tipo === "rede") neuFlash[hop.para] = agora; else if (porCaminho[hop.para]) porCaminho[hop.para].flash = agora; }

  // ---------------------------------------------------------------- desenho
  function intervaloRepouso() { return leve ? 42 : 33; } // ~24 / ~30 fps em repouso; giro e transição sem limite
  function quadro(agora, forcar) {
    raf = 0;
    if (!visivel) return;
    const animado = !reduzido.matches && !document.hidden;
    const emTransicao = trans !== transPara;
    if (!forcar && animado && !emTransicao && !arrasto && agora - ultimoQuadro < intervaloRepouso()) { acordar(); return; }
    ultimoQuadro = agora;
    const t0medida = performance.now();
    avancarTransicao(agora);
    camera(agora);
    projetarTudo();
    const decor = lerp(1, 0.1, trans), casca = lerp(1, 0.85, trans);

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const R = S * zoom;
    // névoa/halo: um sprite escalado (sem gradiente de tela inteira por quadro)
    ctx.globalAlpha = leve ? 0.55 : 1;
    ctx.drawImage(sprites.halo, CX - R * 1.45, CY - R * 1.45, R * 2.9, R * 2.9);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "lighter";

    // casca translúcida com luz de borda: índices separados em faixas (6 trocas de estilo no total)
    const cont = [0, 0, 0, 0, 0, 0];
    for (let i = 0; i < supN; i++) {
      if (leve && i % 3 === 2) continue; // modo leve: 2/3 dos pontos da casca
      const o = i * 3, q = (supIni + i) * 4;
      const nz2 = supNor[o + 1] * sp_ + (-supNor[o] * sy_ + supNor[o + 2] * cy_) * cp_;
      const xb = 1 - Math.abs(nz2), borda = xb * Math.sqrt(xb), frente = (P[q + 2] + 0.9) / 1.8;
      const b = supB[i] * (0.3 + 0.55 * borda + 0.25 * frente);
      const k = supVioleta[i] && b > 0.35 ? 5 : Math.max(0, Math.min(4, Math.floor(b * 5)));
      baldes[k][cont[k]++] = i;
    }
    if (!leve) { // volume azul translúcido (um terço dos pontos, pontos maiores e fracos)
      ctx.fillStyle = rgba([30, 70, 210], 0.045 * casca);
      for (let i = 0; i < supN; i += 3) { const q = (supIni + i) * 4, s = 5.5 * P[q + 3] * zoom; ctx.fillRect(P[q] - s / 2, P[q + 1] - s / 2, s, s); }
    }
    const corFaixa = [[35, 70, 190], [50, 100, 230], [70, 135, 255], [110, 170, 255], [170, 215, 255], [150, 105, 255]];
    const alfaFaixa = [0.14, 0.24, 0.36, 0.5, 0.68, 0.42];
    const zf = Math.min(1.4, zoom);
    for (let k = 0; k < 6; k++) {
      ctx.fillStyle = rgba(corFaixa[k], alfaFaixa[k] * casca * (leve && k >= 3 ? 0.8 : 1));
      const lista = baldes[k], s0 = (k >= 3 ? 1.5 : 1.2) * zf;
      for (let n = 0; n < cont[k]; n++) { const q = (supIni + lista[n]) * 4, s = s0 * P[q + 3]; ctx.fillRect(P[q], P[q + 1], s, s); }
    }

    // rede decorativa em 3 profundidades: uma passada separa os índices; depois 3 caminhos por tipo
    if (decor > 0.01) {
      const prof = (z) => (z < -0.25 ? 0 : z < 0.25 ? 1 : 2), alfaProf = [0.45, 0.75, 1];
      const nf = [0, 0, 0], nd = [0, 0, 0], nn = [0, 0, 0];
      for (let i = 0; i < filamentos.length; i++) { const d = prof(P[(filamentos[i].base + (AMOSTRAS_FIL >> 1)) * 4 + 2]); filD[d][nf[d]++] = i; }
      for (let i = 0; i < dendN; i += 2) { const d = prof(P[(dendIni + i) * 4 + 2]); denD[d][nd[d]++] = i; }
      for (let i = 0; i < neuronios.length; i++) { const d = prof(P[neuronios[i].v * 4 + 2]); neuD[d][nn[d]++] = i; }
      ctx.lineWidth = 0.6;
      for (let d = 0; d < 3; d++) {
        ctx.strokeStyle = rgba([70, 140, 255], 0.17 * decor * alfaProf[d]);
        ctx.beginPath();
        for (let n = 0; n < nf[d]; n++) {
          let q = filamentos[filD[d][n]].base * 4; ctx.moveTo(P[q], P[q + 1]);
          for (let k = 1; k < AMOSTRAS_FIL; k++) { q += 4; ctx.lineTo(P[q], P[q + 1]); }
        }
        ctx.stroke();
        if (!(leve && d === 0)) { // modo leve: sem dendritos na camada mais funda
          ctx.strokeStyle = rgba([120, 180, 255], 0.36 * decor * alfaProf[d]);
          ctx.beginPath();
          for (let n = 0; n < nd[d]; n++) { const a = (dendIni + denD[d][n]) * 4; ctx.moveTo(P[a], P[a + 1]); ctx.lineTo(P[a + 4], P[a + 5]); }
          ctx.stroke();
        }
        ctx.fillStyle = rgba([150, 200, 255], 0.6 * decor * alfaProf[d]);
        for (let n = 0; n < nn[d]; n++) {
          const ne = neuronios[neuD[d][n]], q = ne.v * 4, tam = (ne.nucleo ? 2.4 : 1.5) * P[q + 3];
          ctx.fillRect(P[q] - tam / 2, P[q + 1] - tam / 2, tam, tam);
        }
      }
      // brilho só nos núcleos e nos neurônios recém-atingidos (sprites)
      for (let i = 0; i < neuronios.length; i++) {
        const n = neuronios[i], f = Math.max(0, 1 - (agora - neuFlash[i]) / 650);
        if (!(f > 0 || (n.nucleo && !leve))) continue;
        const q = n.v * 4, rr = ((n.nucleo ? 7 : 4) + f * 12) * (0.8 + 0.4 * (P[q + 2] + 0.9) / 1.8);
        ctx.globalAlpha = (f > 0 ? 0.95 * f : 0.22) * decor;
        ctx.drawImage(f > 0 ? sprites.ciano : sprites.azul, P[q] - rr, P[q + 1] - rr, rr * 2, rr * 2);
      }
      ctx.globalAlpha = 1;
    }

    if (trans > 0.02) desenharPastas(agora);

    // faíscas ciano com rastro (quantidade limitada)
    if (animado) {
      if (agora - ultimaFaisca > lerp(leve ? 900 : 330, 1100, trans)) { ultimaFaisca = agora; novaFaisca(agora); }
      if (trans > 0.9 && agora - ultimaFaiscaProj > 1100) { ultimaFaiscaProj = agora; faiscaProjeto(agora); }
    }
    const vivas = [];
    for (const f of faiscas) {
      const k = (agora - f.t0) / f.porHop, h = Math.floor(k);
      if (h >= f.hops.length) { acender(f, f.hops[f.hops.length - 1], agora); continue; }
      if (f.hopAtual !== h) { if (f.hopAtual != null) acender(f, f.hops[f.hopAtual], agora); f.hopAtual = h; }
      const pos = posFaisca(f.hops[h], k - h);
      f.rastro.push(pos); if (f.rastro.length > 10) f.rastro.shift();
      const al = f.tipo === "rede" ? decor : trans;
      ctx.strokeStyle = rgba(CIANO, 0.55 * al); ctx.lineWidth = 1.8;
      ctx.beginPath(); f.rastro.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke();
      ctx.globalAlpha = 0.95 * al; ctx.drawImage(sprites.ciano, pos[0] - 8, pos[1] - 8, 16, 16); ctx.globalAlpha = 1;
      vivas.push(f);
    }
    faiscas = vivas;
    ctx.globalCompositeOperation = "source-over";
    if (trans > 0.02) desenharRotulos();

    if (medidas.ativo) {
      const fimq = performance.now();
      medidas.custo.push(fimq - t0medida);
      if (medidas.ultimo) {
        medidas.intervalos.push(fimq - medidas.ultimo);
        if (fimq - medidas.ultimo > 200) medidas.lacunas.push({ ms: Math.round(fimq - medidas.ultimo), trans: +trans.toFixed(2), para: transPara, aberto, oculto: document.hidden, custoQuadro: +(fimq - t0medida).toFixed(1) });
      }
      medidas.ultimo = fimq;
    }
    if (animado || trans !== transPara || arrasto || medidas.ativo) acordar();
  }

  // ---------------------------------------------------------------- medição de desempenho (modo de teste)
  const medidas = { ativo: false, custo: [], intervalos: [], ultimo: 0, lacunas: [] };
  async function benchmark() {
    const r = { largura: W, altura: H, dpr, pontos: supN, vertices: nV, filamentos: filamentos.length, modo_leve: leve, neuronios: neuronios.length };
    const resumo = (ms) => {
      const c = medidas.custo.slice().sort((a, b) => a - b), iv = medidas.intervalos;
      const media = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0);
      return { quadros: c.length, fps: +(iv.length / (iv.reduce((x, y) => x + y, 0) / 1000 || 1)).toFixed(1),
        custo_medio_ms: +media(c).toFixed(2), custo_p95_ms: +(c[Math.floor(c.length * 0.95)] || 0).toFixed(2),
        intervalo_medio_ms: +media(iv).toFixed(1), lacunas: medidas.lacunas.slice(0, 5), travamentos_maior_50ms: iv.filter((x) => x > 50).length, maior_intervalo_ms: +Math.max(0, ...iv).toFixed(1) };
    };
    const cenario = (nome, ms, cada) => new Promise((res) => {
      medidas.custo = []; medidas.intervalos = []; medidas.ultimo = 0; medidas.ativo = true; medidas.lacunas = [];
      const fim = performance.now() + ms;
      (function laco() { if (cada) cada(); acordar(); if (performance.now() < fim) requestAnimationFrame(laco); else { medidas.ativo = false; r[nome] = resumo(ms); res(); } })();
    });
    if (transPara === 1) { fechar(); await new Promise((x) => setTimeout(x, 1200)); }
    await cenario("repouso", 6000);
    await cenario("giro", 6000, () => { yaw += 0.03; ultimoArraste = performance.now(); });
    let abrindo = true, prox = 0;
    await cenario("zoom", 8000, () => { const t = performance.now(); if (t > prox) { prox = t + 1400; abrindo ? abrir() : fechar(); abrindo = !abrindo; } });
    fechar();
    return r;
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
      ctx.globalAlpha = (sel ? 0.9 : 0.6 + 0.4 * f) * trans;
      ctx.drawImage(sprites.no, q[0] - rr, q[1] - rr, rr * 2, rr * 2); ctx.globalAlpha = 1;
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
    // nunca deixa o arraste "preso" (perda de captura, janela sem foco): senão a animação não volta ao ritmo de repouso
    const soltar = () => { if (arrasto) { arrasto = null; ultimoArraste = performance.now(); wrap.style.cursor = ""; } };
    wrap.addEventListener("pointercancel", soltar);
    wrap.addEventListener("lostpointercapture", soltar);
    window.addEventListener("blur", soltar);
  }

  // ---------------------------------------------------------------- tamanho
  function recalcular() {
    const box = wrap.getBoundingClientRect();
    W = Math.max(200, box.width); H = Math.max(200, box.height);
    dpr = Math.min(2, window.devicePixelRatio || 1) * (leve ? 0.6 : 1);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    canvas.style.width = W + "px"; canvas.style.height = H + "px";
    S = Math.min(W * 0.4, H * 0.58); CX = W / 2; CY = H * 0.5;
  }

  function acordar() { if (!raf) raf = requestAnimationFrame(quadro); }

  // ---------------------------------------------------------------- API
  function iniciar(opts) {
    wrap = opts.wrap; canvas = opts.canvas; painel = opts.painel; corpoTabela = opts.tabela;
    aoTransicao = opts.aoTransicao || aoTransicao; api = opts.api; toast = opts.toast || toast;
    ctx = canvas.getContext("2d", { alpha: true, desynchronized: true });
    criarSprites();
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
  function definirVisivel(v) { visivel = v; if (v) { ultimoQuadro = 0; acordar(); } else if (raf) { cancelAnimationFrame(raf); raf = 0; } }
  function definirLeve(v) { leve = !!v; recalcular(); if (faiscas.length > maxFaiscas()) faiscas.length = maxFaiscas(); acordar(); }
  function reiniciarVista() { yaw = 0; pitch = 0.08; ultimoArraste = performance.now(); acordar(); }
  function alternarProjeto() { transPara === 1 ? fechar() : abrir(); }
  return { benchmark, definirVisivel, definirLeve, iniciar, abrir, fechar, recarregar, reiniciarVista, alternarProjeto, selecionar: (c) => selecionar(c, true), estaAberto: () => transPara === 1, centro: () => ({ CX, CY, S }) };
})();
