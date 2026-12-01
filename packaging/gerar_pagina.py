"""Gera docs/index.html a partir de packaging/pagina/modelo.html.

Os links de download são ESTÁTICOS (funcionam sem JavaScript e sem a API do GitHub). Rode a cada release:

  py packaging/gerar_pagina.py --estavel 0.3.1 --beta 0.4.0-beta.2 [--beta-publicada] \
     --tarefa caminho/da/tarefa.json --clis "Claude Code 2.1.330 e codex-cli 0.167"

--tarefa é o JSON salvo pelo Selecktus em %APPDATA%\\Selecktus\\tarefas (registro real da execução).
"""
import argparse
import datetime
import html
import json
import os
import re
import struct
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/Imacse/selecktus"
NOME = {"claude": "Claude", "codex": "Codex"}


def png_tamanho(caminho):
    with open(caminho, "rb") as f:
        cab = f.read(24)
    return struct.unpack(">II", cab[16:24]) if cab[:8] == b"\x89PNG\r\n\x1a\n" else (1600, 1000)


def diff_html(diff: str) -> str:
    linhas = []
    for l in diff.splitlines():
        c = "d-arq" if l.startswith(("+++", "---")) else "d-hunk" if l.startswith("@@") else "d-add" if l.startswith("+") else "d-del" if l.startswith("-") else "d-ctx"
        if l.startswith(("diff ", "index ")):
            continue
        linhas.append(f'<span class="{c}">{html.escape(l) or " "}</span>')
    return "".join(linhas)


def md_simples(texto: str) -> str:
    """Markdown mínimo e seguro (tudo é escapado antes): parágrafos, listas, tabelas, **negrito** e `código`."""
    def inline(s):
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    saida, lista, tabela = [], [], []

    def fechar():
        if lista:
            saida.append("<ul>" + "".join(f"<li>{x}</li>" for x in lista) + "</ul>"); lista.clear()
        if tabela:
            linhas = [l for l in tabela if not re.match(r"^\|?\s*:?-{2,}", l.strip().strip("|").strip())]
            cel = lambda l: [inline(c.strip()) for c in l.strip().strip("|").split("|")]
            corpo = "".join("<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{c}</{'th' if i == 0 else 'td'}>" for c in cel(l)) + "</tr>" for i, l in enumerate(linhas))
            saida.append(f"<table>{corpo}</table>"); tabela.clear()
    for linha in texto.splitlines():
        s = linha.strip()
        if s.startswith("|"):
            if lista: fechar()
            tabela.append(s)
        elif re.match(r"^[-*] ", s):
            if tabela: fechar()
            lista.append(inline(s[2:]))
        else:
            fechar()
            if s:
                saida.append(f"<p>{inline(s)}</p>")
    fechar()
    return "".join(saida)


def no(t, tipo, ultimo=False):
    nos = [n for n in t["nodes"] if n["tipo"] == tipo]
    return (nos[-1] if ultimo else nos[0]) if nos else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--estavel", required=True)
    ap.add_argument("--beta", required=True)
    ap.add_argument("--beta-publicada", action="store_true")
    ap.add_argument("--tarefa", required=True)
    ap.add_argument("--clis", required=True)
    a = ap.parse_args()

    t = json.load(open(a.tarefa, encoding="utf-8"))
    if t.get("status") != "concluida" or not t.get("resumo_final"):
        sys.exit("A tarefa precisa estar concluída (registro real completo).")
    r = t["resumo_final"]
    plan, impl, test, rev = no(t, "planejar"), no(t, "implementar"), no(t, "testar", True), no(t, "revisar", True)
    er = rev.get("estruturado") or {}
    tt = test.get("testes") or {}

    def lista(k, cls, prefixo):
        return "".join(f'<div class="{cls}">{prefixo}{html.escape(x if isinstance(x, str) else str(x.get("item")) + ": " + str(x.get("motivo")))}</div>' for x in tt.get(k) or [])
    testes = lista("passou", "t-ok", "✓ ") + lista("falhou", "t-falha", "✗ ") + lista("nao_rodou", "t-nao", "– não rodou: ") or '<div class="t-nao">Nenhum teste registrado.</div>'
    ver = er.get("veredito")
    veredito = f'<span class="veredito {html.escape(ver or "")}">{"Aprovado" if ver == "aprovado" else "Pede mudanças"}</span>' if ver else ""
    probs = "".join(f"<li><b>[{html.escape(p.get('gravidade', '?'))}]</b> {html.escape(p.get('descricao', ''))}</li>" for p in er.get("problemas") or [])
    texto_rev = re.sub(r"```selecktus.*?```", "", rev.get("saida") or "", flags=re.S).strip()
    parecer = (f"<ul>{probs}</ul>" if probs else "") + f'<div class="parecer">{md_simples(texto_rev[:3000])}</div>'
    data = datetime.datetime.fromtimestamp(t["criada"]).strftime("%d/%m/%Y")

    exe = f"Selecktus-Setup-{a.estavel}-x64.exe"
    base = f"{REPO}/releases/download/v{a.estavel}"
    if a.beta_publicada:
        beta_html = (f'<a class="btn sec" href="{REPO}/releases/download/v{a.beta}/Selecktus-Setup-{a.beta}-x64.exe">Baixar beta {a.beta}</a>'
                     f'<ul><li><a href="{REPO}/releases/tag/v{a.beta}">Notas da beta</a> · <a href="{REPO}/releases/download/v{a.beta}/SHA256SUMS.txt">SHA-256</a></li></ul>')
    else:
        beta_html = ('<p class="meta" style="margin:0"><b>Ainda não publicada:</b> esta beta existe só como build local de teste. '
                     'A versão pública para download é a estável.</p>')

    media = os.path.join(RAIZ, "docs", "media")
    dims = {k: png_tamanho(os.path.join(media, f + ".png")) for k, f in (("EXEC", "execucao"), ("EXECD", "execucao-diff"), ("MAPA", "mapa"), ("VOZ", "voz"), ("MCP", "mcp"))}
    valores = {
        "ESTAVEL": a.estavel, "BETA": a.beta, "BETA_HTML": beta_html,
        "URL_EXE": f"{base}/{exe}", "ARQ_EXE": exe, "URL_NOTAS": f"{REPO}/releases/tag/v{a.estavel}", "URL_SHA": f"{base}/SHA256SUMS.txt",
        "DEMO_DATA": data, "DEMO_CLIS": html.escape(a.clis), "DEMO_PEDIDO": html.escape(t["pedido"]),
        "PLAN_AG": plan.get("agente", ""), "PLAN_NOME": NOME.get(plan.get("agente"), "—"),
        "IMPL_AG": impl.get("agente", ""), "IMPL_NOME": NOME.get(impl.get("agente"), "—"),
        "TEST_AG": test.get("agente", ""), "TEST_NOME": NOME.get(test.get("agente"), "—"),
        "REV_AG": rev.get("agente", ""), "REV_NOME": NOME.get(rev.get("agente"), "—"),
        "DEMO_DIFF": diff_html(r.get("diff") or ""), "DEMO_DIFFSTAT": html.escape((r.get("diffstat") or "").splitlines()[-1].strip() if r.get("diffstat") else ""),
        "DEMO_TESTES": testes, "DEMO_VEREDITO": veredito, "DEMO_PARECER": parecer,
    }
    for k, (w, h) in dims.items():
        valores[f"LARG_{k}"], valores[f"ALT_{k}"] = str(w), str(h)
    modelo = open(os.path.join(RAIZ, "packaging", "pagina", "modelo.html"), encoding="utf-8").read()
    saida = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: valores[m.group(1)], modelo)
    restantes = re.findall(r"\{\{[A-Z_]+\}\}", saida)
    if restantes:
        sys.exit(f"Marcadores sem valor: {restantes}")
    open(os.path.join(RAIZ, "docs", "index.html"), "w", encoding="utf-8").write(saida)
    print("docs/index.html gerado:", a.estavel, "estável |", a.beta, "beta", "(publicada)" if a.beta_publicada else "(local)")


if __name__ == "__main__":
    main()
