"""Ações do assistente de voz: conjunto EXPLÍCITO de intenções. O texto reconhecido nunca vira comando de terminal.

Intenções: abrir YouTube, pesquisar no YouTube, abrir um aplicativo autorizado, clicar num elemento de um aplicativo
autorizado (Windows UI Automation; clique simulado só como último recurso), tarefa de programação (vai para o
Claude Code/Codex no modo e na pasta ativos). Ações sensíveis (enviar, publicar, instalar, apagar/sobrescrever,
comprar, alterar configurações do sistema) exigem confirmação explícita com ação e alvo exatos.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import tempfile
import threading
import unicodedata
import urllib.parse

from .util import CREATE_NO_WINDOW, new_id

# Glossário de correções do reconhecedor (o modelo pequeno não conhece alguns termos técnicos).
GLOSSARIO = {r"\bvender\b(?=\s*$)": "Blender", r"\bblend\b": "Blender", r"\broblóx\b|\brobox\b": "Roblox",
             r"\bpai ton\b|\bpaiton\b": "Python", r"\bcódex\b|\bcode x\b": "Codex", r"\bcláudio\b(?= code)": "Claude",
             r"\byou tube\b|\biutubi\b": "YouTube"}

APPS_PADRAO = [
    {"nome": "Calculadora", "aliases": ["calculadora", "calc"], "abrir": "calc.exe", "janela": "Calculadora"},
    {"nome": "Bloco de Notas", "aliases": ["bloco de notas", "notepad", "bloco"], "abrir": "notepad.exe", "janela": "Bloco de Notas"},
    {"nome": "Paint", "aliases": ["paint"], "abrir": "mspaint.exe", "janela": "Paint"},
    {"nome": "Explorador de Arquivos", "aliases": ["explorador", "explorador de arquivos", "arquivos"], "abrir": "explorer.exe", "janela": "Explorador de Arquivos"},
    {"nome": "Blender", "aliases": ["blender"], "abrir": r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe", "janela": "Blender"},
]

SENSIVEIS = [  # (padrão, ação mostrada ao usuário)
    (r"\b(envi\w*|mand\w*)\b.*\b(mensagem|e-?mail|whats\w*|zap)\b", "Enviar mensagem"),
    (r"\b(public\w*|post\w*)\b", "Publicar conteúdo"),
    (r"\b(instal\w*)\b", "Instalar programa"),
    (r"\b(apag\w*|exclu\w*|delet\w*|remov\w*)\b", "Apagar"),
    (r"\b(sobrescrev\w*|substitu\w*)\b", "Sobrescrever arquivo"),
    (r"\b(compr\w*|pag(a|ar|ue)\b)", "Fazer compra/pagamento"),
    (r"\b(configura\w*|desativ\w*|ativ\w* o|desliga\w* o (firewall|antivirus|defender))\b.*\b(sistema|windows|firewall|antivirus|defender|rede|registro)\b", "Alterar configuração do sistema"),
]
PROGRAMACAO = re.compile(r"\b(corrij\w*|implement\w*|cri\w*|refator\w*|test\w*|revis\w*|adicion\w*|funç\w*|func\w*|arquivo|código|codigo|bug|erro|script|projeto|commit|classe|componente)\b", re.I)


def sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def corrigir(texto: str) -> str:
    t = texto
    for pad, troca in GLOSSARIO.items():
        t = re.sub(pad, troca, t, flags=re.I)
    return t.strip()


def interpretar(texto: str, conf: float, apps: list[dict]) -> dict:
    """Devolve a intenção: {tipo, descricao, alvo, ...}. Não executa nada."""
    t = corrigir(texto)
    n = sem_acento(t.lower())
    if conf and conf < 0.5 or len(n.split()) < 2:
        return {"tipo": "esclarecer", "texto": t, "descricao": f"Não entendi com segurança: “{t}”."}
    # 1) ações sensíveis sempre pedem confirmação explícita
    for pad, acao in SENSIVEIS:
        if re.search(pad, n):
            alvo = re.sub(r"^\s*\S+\s+(o|a|os|as|um|uma)?\s*", "", t, count=1).strip() or t
            return {"tipo": "confirmar", "acao": acao, "alvo": alvo, "texto": t,
                    "descricao": f"{acao}: {alvo}", "encaminhar": "agente"}
    # 2) YouTube
    if "youtube" in n:
        m = re.search(r"\b(pesquis\w*|procur\w*|busc\w*)\s+(no youtube\s+)?(por\s+|sobre\s+)?(.+)$", t, re.I)
        if m and m.group(4).strip():
            q = re.sub(r"^(no|o)\s+youtube\s+", "", m.group(4).strip(), flags=re.I)
            return {"tipo": "youtube_pesquisar", "consulta": q, "texto": t, "descricao": f"Pesquisar no YouTube: “{q}”",
                    "url": "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)}
        return {"tipo": "youtube_abrir", "texto": t, "descricao": "Abrir o YouTube", "url": "https://www.youtube.com/"}
    # 3) clicar em um elemento de um aplicativo autorizado (UI Automation)
    m = re.search(r"\b(clic\w*|apert\w*|pression\w*|toc\w*)\s+(em|no|na|o|a)?\s*(.+?)\s+(no|na|do|da)\s+(.+)$", t, re.I)
    if not m:  # o reconhecedor às vezes engole o "na": tenta o aplicativo nas últimas palavras
        m2 = re.search(r"\b(clic\w*|apert\w*|pression\w*|toc\w*)\s+(em|no|na|o|a)?\s*(.+)$", t, re.I)
        if m2:
            pal = m2.group(3).split()
            for k in (2, 1):
                app = achar_app(" ".join(pal[-k:]), apps) if len(pal) > k else None
                if app:
                    el = " ".join(pal[:-k]).strip()
                    return {"tipo": "clicar", "elemento": el, "app": app, "texto": t,
                            "descricao": f"Clicar em “{el}” na janela “{app['janela']}”"}
    if m:
        app = achar_app(m.group(5), apps)
        if not app:
            return {"tipo": "esclarecer", "texto": t, "descricao": f"O aplicativo “{m.group(5)}” não está na lista de aplicativos autorizados."}
        return {"tipo": "clicar", "elemento": m.group(3).strip(), "app": app, "texto": t,
                "descricao": f"Clicar em “{m.group(3).strip()}” na janela “{app['janela']}”"}
    # 4) abrir aplicativo autorizado
    m = re.search(r"\b(abr\w*|abril|inici\w*|execut\w*)\s+(o|a)?\s*(.+)$", t, re.I)
    if m and not PROGRAMACAO.search(n):
        app = achar_app(m.group(3), apps)
        if app:
            return {"tipo": "abrir_app", "app": app, "texto": t, "descricao": f"Abrir o aplicativo {app['nome']}"}
        return {"tipo": "esclarecer", "texto": t, "descricao": f"Não conheço o aplicativo “{m.group(3)}”. Autorize-o nas configurações de voz ou envie como tarefa."}
    # 5) programação → agentes
    if PROGRAMACAO.search(n):
        return {"tipo": "tarefa", "texto": t, "descricao": "Enviar como tarefa aos agentes"}
    return {"tipo": "esclarecer", "texto": t, "descricao": f"Não sei qual ação fazer com: “{t}”."}


def achar_app(nome: str, apps: list[dict]) -> dict | None:
    alvo = sem_acento(nome.lower()).strip(" .,")
    melhor, nota = None, 0.0
    for a in apps:
        for al in [a["nome"]] + a.get("aliases", []):
            r = difflib.SequenceMatcher(None, alvo, sem_acento(al.lower())).ratio()
            if alvo.startswith(sem_acento(al.lower())):
                r = 1.0
            if r > nota:
                melhor, nota = a, r
    return melhor if nota >= 0.75 else None


# ------------------------------------------------------------------ Windows UI Automation (PowerShell, sem dependências)
_UIA_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type @'
using System; using System.Runtime.InteropServices;
public class SkU { [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
 [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e); }
'@
$A = [System.Windows.Automation.AutomationElement]
$raiz = $A::RootElement
$janela = $raiz.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition) |
  Where-Object { $_.Current.Name -like ('*' + $env:SK_JANELA + '*') } | Select-Object -First 1
if (-not $janela) { @{ ok = $false; erro = 'Janela não encontrada: ' + $env:SK_JANELA } | ConvertTo-Json -Compress; exit }
$proc = (Get-Process -Id $janela.Current.ProcessId -ErrorAction SilentlyContinue).ProcessName
$cond = New-Object System.Windows.Automation.PropertyCondition($A::IsInvokePatternAvailableProperty, $true)
$els = $janela.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
if ($env:SK_ACAO -eq 'listar') {
  @{ ok = $true; janela = $janela.Current.Name; processo = $proc; elementos = @($els | ForEach-Object { $_.Current.Name } | Where-Object { $_ } | Select-Object -Unique) } | ConvertTo-Json -Compress -Depth 3; exit
}
$el = $els | Where-Object { $_.Current.Name -eq $env:SK_ALVO } | Select-Object -First 1
if (-not $el) { @{ ok = $false; erro = 'Elemento não encontrado: ' + $env:SK_ALVO; janela = $janela.Current.Name } | ConvertTo-Json -Compress; exit }
try {
  $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $metodo = 'UI Automation (Invoke)'
} catch {
  $r = $el.Current.BoundingRectangle; [SkU]::SetForegroundWindow([IntPtr]$janela.Current.NativeWindowHandle) | Out-Null
  [SkU]::SetCursorPos([int]($r.X + $r.Width / 2), [int]($r.Y + $r.Height / 2)) | Out-Null
  [SkU]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); [SkU]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero); $metodo = 'clique simulado'
}
@{ ok = $true; janela = $janela.Current.Name; processo = $proc; elemento = $el.Current.Name; metodo = $metodo } | ConvertTo-Json -Compress
"""


class UIA:
    def __init__(self):
        self.proc: subprocess.Popen | None = None

    def _rodar(self, janela, acao, alvo=""):
        env = dict(os.environ, SK_JANELA=janela, SK_ACAO=acao, SK_ALVO=alvo)  # parâmetros por ambiente, nunca no script
        script = os.path.join(tempfile.gettempdir(), "selecktus-uia.ps1")  # conteúdo fixo, sem dados do usuário
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(_UIA_PS)
        self.proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                     creationflags=CREATE_NO_WINDOW)
        out, err = self.proc.communicate(timeout=25)
        self.proc = None
        txt = out.decode("utf-8", "replace").strip().splitlines()
        try:
            return json.loads(txt[-1]) if txt else {"ok": False, "erro": err.decode("utf-8", "replace")[-300:]}
        except json.JSONDecodeError:
            return {"ok": False, "erro": (txt[-1] if txt else "")[:300]}

    def clicar(self, janela: str, elemento_falado: str) -> dict:
        lista = self._rodar(janela, "listar")
        if not lista.get("ok"):
            return lista
        nomes = lista.get("elementos") or []
        if isinstance(nomes, str):
            nomes = [nomes]
        from .voz import _fonetico  # compara pela pronúncia: o reconhecedor erra a grafia ("cetim" → "Sete")
        alvo = _fonetico(elemento_falado)
        notas = sorted(((max(difflib.SequenceMatcher(None, alvo, _fonetico(nm)).ratio(),
                             difflib.SequenceMatcher(None, sem_acento(elemento_falado.lower()), sem_acento(nm.lower())).ratio()), nm)
                        for nm in nomes), reverse=True)
        if not notas or notas[0][0] < 0.6:
            return {"ok": False, "janela": lista.get("janela"), "erro": f"Não achei “{elemento_falado}” na janela."}
        r = self._rodar(janela, "clicar", notas[0][1])
        r.setdefault("janela", lista.get("janela")); r.setdefault("processo", lista.get("processo"))
        return r

    def interromper(self):
        p = self.proc
        if p and p.poll() is None:
            p.kill()


class Assistente:
    """Executa as intenções interpretadas, com confirmações pendentes visíveis na interface."""

    def __init__(self, store, orch, emit):
        self.store, self.orch, self.emit = store, orch, emit
        self.uia = UIA()
        self.pendentes: dict[str, dict] = {}
        self.interrompido = threading.Event()

    def apps(self):
        return self.store.state["config"].get("apps_autorizados") or APPS_PADRAO

    def tratar(self, texto, conf, origem="palavra", original=None) -> dict:
        self.interrompido.clear()
        it = interpretar(texto, conf, self.apps())
        it.update(id=new_id("v"), origem=origem, ouvido=original or texto, confianca=round(conf or 0, 2))
        if it["tipo"] in ("confirmar", "esclarecer") or origem == "ditado" or (it["tipo"] == "tarefa" and origem == "palavra"):
            self.pendentes[it["id"]] = it  # aguarda confirmação, correção ou o botão "Executar"
        self.emit("voz_intencao", it)
        if it["tipo"] in ("youtube_abrir", "youtube_pesquisar", "abrir_app", "clicar") and origem == "palavra":
            self.executar(it)
        return it

    def executar(self, it: dict) -> dict:
        if self.interrompido.is_set():
            return {"ok": False, "erro": "interrompido"}
        self.emit("voz", {"estado": "executando", "descricao": it["descricao"]})
        res = {"ok": True}
        try:
            if it["tipo"] in ("youtube_abrir", "youtube_pesquisar"):
                os.startfile(it["url"])  # navegador padrão; não digita nada em outras janelas
                res["janela"] = "navegador padrão"
            elif it["tipo"] == "abrir_app":
                os.startfile(it["app"]["abrir"])
                res["janela"] = it["app"]["janela"]
            elif it["tipo"] == "clicar":
                self.emit("voz_controle", {"janela": it["app"]["janela"], "acao": it["descricao"]})
                res = self.uia.clicar(it["app"]["janela"], it["elemento"])
                self.emit("voz_controle", {"janela": res.get("janela") or it["app"]["janela"], "processo": res.get("processo"), "fim": True})
            elif it["tipo"] in ("tarefa", "confirmar"):
                pedido = it["texto"] if it["tipo"] == "tarefa" else f"{it['acao']} — {it['alvo']}. (Pedido por voz, confirmado pelo usuário: {it['texto']})"
                self.orch.submit(pedido)
                res["janela"] = "agentes"
        except Exception as e:
            res = {"ok": False, "erro": str(e)}
        self.emit("voz_resultado", {"id": it.get("id"), "descricao": it["descricao"], **res})
        return res

    def responder(self, vid: str, escolha: str) -> dict:
        it = self.pendentes.pop(vid, None)
        if not it:
            raise ValueError("Pedido de voz não encontrado ou já respondido.")
        if escolha == "confirmar" and it["tipo"] == "confirmar":
            return self.executar(it)
        if escolha == "executar" and it["tipo"] in ("youtube_abrir", "youtube_pesquisar", "abrir_app", "clicar", "tarefa"):
            return self.executar(it)
        if escolha == "tarefa":
            it["tipo"] = "tarefa"
            return self.executar(it)
        self.emit("voz_resultado", {"id": vid, "ok": False, "cancelado": True, "descricao": it["descricao"]})
        return {"ok": False, "cancelado": True}

    def interromper(self):
        self.interrompido.set()
        self.uia.interromper()
        self.pendentes.clear()
        self.emit("voz_controle", {"fim": True, "interrompido": True})
