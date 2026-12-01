"use strict";
// Camada desktop do Selecktus: janela própria (Chromium embutido no Electron, sem Edge/WebView2).
// Inicia o serviço local (Python empacotado) ao abrir e o encerra ao fechar.
const { app, BrowserWindow, dialog, ipcMain, shell, Menu, globalShortcut } = require("electron");
const { spawn, execFile } = require("child_process");
const path = require("path");
const fs = require("fs");
const os = require("os");

// mesma pasta de dados do serviço local (%APPDATA%\Selecktus: histórico e configuração)
function pastaDados() {
  if (process.env.SELECKTUS_DATA) return process.env.SELECKTUS_DATA; // mesma regra do serviço Python
  let base = process.env.APPDATA;
  if (!base) { try { base = app.getPath("appData"); } catch { base = path.join(os.homedir(), "AppData", "Roaming"); } }
  return path.join(base, "Selecktus");
}
// dados da janela (cache do Chromium) separados dos dados do app
app.setPath("userData", path.join(pastaDados(), "janela-desktop"));
app.setAppUserModelId("io.github.imacse.selecktus");

if (!app.requestSingleInstanceLock()) {
  app.quit();
}

let janela = null;
let servidor = null;
let origem = null;
let encerrando = false;

function logPath() {
  return path.join(pastaDados(), "servidor-desktop.log");
}

function comandoServidor() {
  const args = ["--sem-janela", "--pai", String(process.pid)];
  if (app.isPackaged) {
    return { cmd: path.join(process.resourcesPath, "servidor", "selecktus-servidor.exe"), args, cwd: path.join(process.resourcesPath, "servidor") };
  }
  // desenvolvimento: usa o Python do sistema e o código do repositório
  return { cmd: "py", args: ["-m", "selecktus", ...args], cwd: path.join(__dirname, "..") };
}

function iniciarServidor() {
  return new Promise((resolve, reject) => {
    const { cmd, args, cwd } = comandoServidor();
    fs.mkdirSync(path.dirname(logPath()), { recursive: true });
    const log = fs.createWriteStream(logPath(), { flags: "w" });
    servidor = spawn(cmd, args, { cwd, windowsHide: true, env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
    let buffer = "";
    const prazo = setTimeout(() => reject(new Error("O serviço local não respondeu em 40 segundos.")), 40000);
    servidor.stdout.on("data", (d) => {
      const txt = d.toString("utf8");
      buffer += txt;
      // não grava o token no log
      log.write(txt.replace(/t=[A-Za-z0-9_-]+/g, "t=[REDIGIDO]"));
      const m = buffer.match(/http:\/\/127\.0\.0\.1:\d+\/\?t=[A-Za-z0-9_-]+/);
      if (m) { clearTimeout(prazo); resolve(m[0]); }
    });
    servidor.stderr.on("data", (d) => log.write(d.toString("utf8").replace(/t=[A-Za-z0-9_-]+/g, "t=[REDIGIDO]")));
    servidor.on("error", (e) => { clearTimeout(prazo); reject(e); });
    servidor.on("exit", (code) => {
      clearTimeout(prazo);
      if (!encerrando) {
        if (!janela) reject(new Error(`O serviço local terminou (código ${code}).`));
        else dialog.showErrorBox("Selecktus", `O serviço local do Selecktus parou (código ${code}). Veja o log em:\n${logPath()}`);
      }
    });
  });
}

function pararServidor() {
  if (!servidor || servidor.exitCode !== null) return;
  encerrando = true;
  // encerra o serviço e os agentes que ele iniciou (árvore de processos)
  try { execFile("taskkill", ["/T", "/F", "/PID", String(servidor.pid)], { windowsHide: true }); } catch { servidor.kill(); }
}

async function criarJanela() {
  janela = new BrowserWindow({
    width: 1500, height: 920, minWidth: 1000, minHeight: 640,
    title: "Selecktus", backgroundColor: "#070a12", show: false, autoHideMenuBar: true,
    icon: app.isPackaged ? undefined : path.join(__dirname, "..", "packaging", "selecktus.ico"),
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  Menu.setApplicationMenu(null);
  janela.once("ready-to-show", () => janela.show());
  janela.on("closed", () => { janela = null; });

  // navegação restrita ao serviço local; links externos abrem no navegador padrão
  janela.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url) && !url.startsWith(origem)) shell.openExternal(url);
    return { action: "deny" };
  });
  janela.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith(origem)) { e.preventDefault(); if (/^https?:\/\//.test(url)) shell.openExternal(url); }
  });

  await janela.loadFile(path.join(__dirname, "carregando.html")).catch(() => {});
  try {
    const url = await iniciarServidor();
    origem = new URL(url).origin;
    await janela.loadURL(url);
    // atalhos globais do assistente de voz: falar e interromper (funcionam com a janela em segundo plano)
    const atalhos = { "CommandOrControl+Alt+V": "falar", "CommandOrControl+Alt+End": "interromper" };
    const ocupados = [];
    for (const [tecla, nome] of Object.entries(atalhos)) {
      let ok = false;
      try { ok = globalShortcut.register(tecla, () => { if (janela) janela.webContents.send("selecktus:atalho", nome); }); } catch {}
      if (!ok) ocupados.push(tecla.replace("CommandOrControl", "Ctrl"));
    }
    if (ocupados.length) janela.webContents.send("selecktus:atalho", "ocupado:" + ocupados.join(", "));
    if (process.env.SELECKTUS_BENCH) { // modo de medição: roda o benchmark do cérebro, grava o JSON e fecha
      setTimeout(async () => {
        try {
          // CPU somada de todos os processos do app (janela, GPU, serviço não incluso): repouso e minimizado
          const espera = (ms) => new Promise((x) => setTimeout(x, ms));
          const cpu = () => app.getAppMetrics().reduce((s, m) => s + m.cpu.percentCPUUsage, 0);
          if (process.env.SELECKTUS_BENCH_LEVE) { await janela.webContents.executeJavaScript("window.__modoLeve && window.__modoLeve(true)"); await espera(1500); }
          cpu(); await espera(10000); const cpuRepouso = cpu();
          janela.minimize(); await espera(2000); cpu(); await espera(8000); const cpuMinimizado = cpu();
          janela.restore(); await espera(2500);
          const r = await janela.webContents.executeJavaScript("Cerebro.benchmark()");
          r.cpu_repouso_pct = +cpuRepouso.toFixed(1); r.cpu_minimizado_pct = +cpuMinimizado.toFixed(1);
          fs.writeFileSync(process.env.SELECKTUS_BENCH, JSON.stringify(r, null, 1));
        } catch (e) { fs.writeFileSync(process.env.SELECKTUS_BENCH, JSON.stringify({ erro: String(e) })); }
        app.quit();
      }, 5000);
    }
    if (process.env.SELECKTUS_CAPTURAS) { // modo de capturas (documentação): roteiro JSON [{nome, js, espera}] -> PNGs reais da janela
      setTimeout(async () => {
        const espera = (ms) => new Promise((x) => setTimeout(x, ms));
        try {
          const cfg = JSON.parse(fs.readFileSync(process.env.SELECKTUS_CAPTURAS, "utf8"));
          if (cfg.largura) janela.setContentSize(cfg.largura, cfg.altura);
          if (cfg.zoom) janela.webContents.setZoomFactor(cfg.zoom);
          await espera(1500);
          for (const p of cfg.passos) {
            if (p.js) await janela.webContents.executeJavaScript(p.js);
            await espera(p.espera || 800);
            if (!p.nome) continue;
            let rect;
            if (p.seletor) { // recorta um elemento (coordenadas em pixels da janela, já com o zoom)
              const r = await janela.webContents.executeJavaScript(`(() => { const e = document.querySelector(${JSON.stringify(p.seletor)}); const b = e.getBoundingClientRect(); return { x: b.left, y: b.top, width: b.width, height: b.height }; })()`);
              const z = janela.webContents.getZoomFactor();
              rect = { x: Math.round(r.x * z), y: Math.round(r.y * z), width: Math.round(r.width * z), height: Math.round(r.height * z) };
            }
            fs.writeFileSync(path.join(cfg.saida, p.nome + ".png"), (await janela.webContents.capturePage(rect)).toPNG());
          }
        } catch (e) { fs.writeFileSync(path.join(path.dirname(process.env.SELECKTUS_CAPTURAS), "erro-capturas.txt"), String(e)); }
        app.quit();
      }, 4000);
    }
  } catch (e) {
    dialog.showErrorBox("Selecktus", "Não foi possível iniciar o Selecktus: " + e.message + "\n\nLog: " + logPath());
    app.quit();
  }
}

ipcMain.handle("selecktus:escolher-pasta", async (_e, inicial) => {
  const r = await dialog.showOpenDialog(janela, {
    title: "Selecktus — escolha a pasta do projeto",
    defaultPath: inicial || os.homedir(),
    properties: ["openDirectory", "createDirectory"],
  });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle("selecktus:versao", () => app.getVersion());

app.on("second-instance", () => { if (janela) { if (janela.isMinimized()) janela.restore(); janela.focus(); } });
app.whenReady().then(criarJanela);
app.on("window-all-closed", () => { pararServidor(); app.quit(); });
app.on("before-quit", pararServidor);
app.on("will-quit", () => globalShortcut.unregisterAll());
