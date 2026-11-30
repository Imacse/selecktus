"use strict";
// Ponte mínima e segura entre a interface e o app desktop (sem acesso ao Node na página).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("selecktusDesktop", {
  escolherPasta: (inicial) => ipcRenderer.invoke("selecktus:escolher-pasta", inicial || ""),
  versao: () => ipcRenderer.invoke("selecktus:versao"),
  onAtalho: (cb) => ipcRenderer.on("selecktus:atalho", (_e, nome) => cb(String(nome))),
});
