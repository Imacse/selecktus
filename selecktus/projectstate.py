"""Fotografia do estado do projeto: detecta arquivos alterados e gera diff do Git."""
from __future__ import annotations

import hashlib
import os

from .util import run_quick

IGNORE_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".selecktus", ".next", "target"}
MAX_FILES = 20000


def is_git(path: str) -> bool:
    rc, out, _ = run_quick(["git", "rev-parse", "--is-inside-work-tree"], cwd=path, timeout=15)
    return rc == 0 and out.strip() == "true"


def tree(path: str, max_depth: int = 4, max_entries: int = 600, max_per_dir: int = 80) -> dict:
    """Árvore real de pastas e arquivos para o mapa do projeto (sem pastas ocultas, de build ou dependências)."""
    contador = [0]

    def nodo(full: str, rel: str, depth: int) -> dict:
        n = {"nome": os.path.basename(full) or full, "caminho": rel, "tipo": "pasta", "filhos": [], "truncado": False}
        if depth >= max_depth:
            n["truncado"] = True
            return n
        try:
            entradas = sorted(os.scandir(full), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
        except OSError:
            return n
        for i, e in enumerate(entradas):
            if contador[0] >= max_entries or i >= max_per_dir:
                n["truncado"] = True
                break
            if e.name.startswith(".") or e.name in IGNORE_DIRS:
                continue
            filho_rel = (rel + "/" + e.name) if rel else e.name
            contador[0] += 1
            if e.is_dir(follow_symlinks=False):
                n["filhos"].append(nodo(e.path, filho_rel, depth + 1))
            elif e.is_file(follow_symlinks=False):
                n["filhos"].append({"nome": e.name, "caminho": filho_rel, "tipo": "arquivo"})
        return n

    raiz = nodo(path, "", 0)
    raiz["nome"] = os.path.basename(os.path.normpath(path)) or path
    return raiz


def snapshot(path: str) -> dict:
    """{relpath: assinatura} usando tamanho+mtime e hash de arquivos pequenos."""
    files = {}
    count = 0
    for root, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for n in names:
            full = os.path.join(root, n)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = os.path.relpath(full, path).replace("\\", "/")
            sig = f"{st.st_size}:{int(st.st_mtime_ns)}"
            if st.st_size < 2_000_000:
                try:
                    with open(full, "rb") as f:
                        sig = hashlib.sha1(f.read()).hexdigest()
                except OSError:
                    pass
            files[rel] = sig
            count += 1
            if count >= MAX_FILES:
                return files
    return files


def changed(before: dict, after: dict) -> list[dict]:
    out = []
    for k in sorted(set(before) | set(after)):
        if k not in before:
            out.append({"caminho": k, "tipo": "criado"})
        elif k not in after:
            out.append({"caminho": k, "tipo": "removido"})
        elif before[k] != after[k]:
            out.append({"caminho": k, "tipo": "modificado"})
    return out


def git_diff(path: str, max_chars: int = 60000) -> str:
    if not is_git(path):
        return ""
    rc, out, _ = run_quick(["git", "diff", "--no-color", "HEAD"], cwd=path, timeout=30)
    if rc != 0:  # repositório sem commits
        rc, out, _ = run_quick(["git", "diff", "--no-color"], cwd=path, timeout=30)
    rc2, untracked, _ = run_quick(["git", "ls-files", "--others", "--exclude-standard"], cwd=path, timeout=30)
    if untracked.strip():
        out += "\n# Arquivos novos (não rastreados):\n" + "\n".join("+ " + u for u in untracked.split("\n") if u)
    if len(out) > max_chars:
        out = out[:max_chars] + f"\n… diff truncado ({len(out)} caracteres)"
    return out


def diff_arquivos(path: str, mudancas: list[dict], max_chars: int = 40000) -> str:
    """Diff (em relação ao último commit) só dos arquivos alterados; arquivos novos aparecem inteiros.
    Fora de um repositório Git devolve vazio (a interface mostra apenas a lista de arquivos)."""
    if not mudancas or not is_git(path):
        return ""
    rastreados = [c["caminho"] for c in mudancas if c["tipo"] != "criado"]
    partes = []
    if rastreados:
        rc, out, _ = run_quick(["git", "diff", "--no-color", "HEAD", "--", *rastreados], cwd=path, timeout=30)
        if rc == 0 and out.strip():
            partes.append(out.rstrip())
    for c in mudancas:
        if c["tipo"] != "criado":
            continue
        full = os.path.join(path, c["caminho"])
        try:
            if os.path.getsize(full) > 200_000:
                partes.append(f"--- /dev/null\n+++ b/{c['caminho']}\n(arquivo novo grande, omitido)")
                continue
            with open(full, encoding="utf-8", errors="replace") as f:
                linhas = f.read().splitlines()
        except OSError:
            continue
        corpo = "\n".join("+" + linha for linha in linhas[:400])
        partes.append(f"--- /dev/null\n+++ b/{c['caminho']}\n@@ -0,0 +1,{len(linhas)} @@\n{corpo}")
    out = "\n".join(partes)
    if len(out) > max_chars:
        out = out[:max_chars] + f"\n… diff truncado ({len(out)} caracteres)"
    return out


def scene_files_touched(changes: list[dict]) -> list[str]:
    """Arquivos de cena existentes que foram sobrescritos/removidos."""
    exts = (".blend", ".rbxl", ".rbxlx", ".rbxm", ".rbxmx")
    return [c["caminho"] for c in changes if c["tipo"] in ("modificado", "removido") and c["caminho"].lower().endswith(exts)]
