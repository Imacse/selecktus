"""Inicia o Selecktus: servidor local + janela de aplicativo do Microsoft Edge."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import webbrowser

from . import __version__
from .server import serve
from .store import data_dir


def escolher_pasta(inicial: str, saida: str) -> None:
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    p = filedialog.askdirectory(initialdir=inicial, title="Selecktus — escolha a pasta do projeto")
    with open(saida, "w", encoding="utf-8") as f:
        f.write(p or "")


def find_edge():
    for p in (os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
              shutil.which("msedge") or ""):
        if p and os.path.isfile(p):
            return p
    return None


def main():
    if sys.stdout is None:  # pythonw (sem console)
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.path.join(data_dir(), "erros.log"), "a", encoding="utf-8")
    if len(sys.argv) >= 4 and sys.argv[1] == "--escolher-pasta":
        escolher_pasta(sys.argv[2], sys.argv[3])
        return
    ap = argparse.ArgumentParser(prog="selecktus", description="Selecktus — Claude Code e Codex no mesmo chat")
    ap.add_argument("--porta", type=int, default=0)
    ap.add_argument("--versao", action="version", version=f"Selecktus {__version__}")
    ap.add_argument("--sem-janela", action="store_true", help="só o servidor; imprime a URL")
    args = ap.parse_args()
    app, httpd = serve(args.porta)
    url = f"http://127.0.0.1:{httpd.server_port}/?t={app.token}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print(f"Selecktus rodando em http://127.0.0.1:{httpd.server_port}/ (token na janela aberta)", flush=True)
    if args.sem_janela:
        print(url, flush=True)
        # o .exe sem console não tem stdout: deixa a URL local (válida só nesta execução) para diagnóstico
        with open(os.path.join(data_dir(), "url-sem-janela.txt"), "w", encoding="utf-8") as f:
            f.write(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return
    edge = find_edge()
    if edge:
        profile = os.path.join(data_dir(), "janela")
        proc = subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                                 "--disable-features=Translate", "--window-size=1500,920"])
        proc.wait()
    else:
        webbrowser.open(url)
        print("Edge não encontrado; abri no navegador padrão. Feche este console para encerrar.")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    app.orch.stop()
    httpd.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    main()
