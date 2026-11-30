"""Assistente de voz do Selecktus: captura do microfone e transcrição 100% local (Vosk, pt-BR).

- Nenhum áudio sai do PC e nenhum áudio bruto é salvo (os blocos de som só passam pela memória).
- Ditado (botão/atalho): ouve uma frase e devolve o texto para o usuário corrigir antes de enviar.
- Palavra-chave "Selecktus" (desligada por padrão): o microfone fica aberto e o reconhecedor local procura a
  palavra de ativação; a captura do pedido só começa quando ela é detectada.
Estados: desligado, carregando, aguardando, ouvindo, processando, executando, erro.
"""
from __future__ import annotations

import difflib
import json
import os
import queue
import re
import sys
import threading
import time
import unicodedata
import wave

TAXA = 16000
NOME_MODELO = "vosk-model-small-pt-0.3"


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def _fonetico(s: str) -> str:
    s = _sem_acento(s)
    for a, b in (("ck", "c"), ("ct", "t"), ("k", "c"), ("x", "s"), ("ss", "s"), ("z", "s"), ("ce", "se"), ("ci", "si"), ("th", "t")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]", "", s)


# Como o modelo pequeno ouve "Selecktus" (palavra fora do vocabulário): variantes medidas e prováveis.
VARIANTES_PALAVRA = ["seletus", "seletos", "seleto", "selecto", "selectos", "selectus", "decretos", "celetos", "seletu",
                     "silectos", "seletiu", "seletas", "seleta"]


# Palavras reais parecidas que NÃO ativam o assistente.
NAO_ATIVAM = {"seletor", "seletores", "selecao", "selecoes", "seleciona", "selecione", "selecionar", "selecionado",
              "selecionados", "selecionada", "seletiva", "seletivo", "decreto"}


def detectar_palavra(texto: str) -> tuple[bool, str]:
    """Procura a palavra de ativação nas 2 primeiras palavras. Devolve (achou, resto do pedido)."""
    toks = texto.split()
    for ini in range(min(2, len(toks))):
        for n in (1, 2):
            if any(_sem_acento(x) in NAO_ATIVAM for x in toks[ini:ini + n]):
                continue
            cand = _fonetico("".join(toks[ini:ini + n]))
            if len(cand) < 4:
                continue
            melhor = max(difflib.SequenceMatcher(None, cand, _fonetico(v)).ratio() for v in VARIANTES_PALAVRA)
            if melhor >= 0.8:
                return True, " ".join(toks[ini + n:]).strip(" ,.")
    return False, ""


def caminho_modelo() -> str | None:
    cands = [os.environ.get("SELECKTUS_VOSK_MODEL", "")]
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cands += [os.path.join(base, "modelos", NOME_MODELO)]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "final.mdl")) or (c and os.path.isfile(os.path.join(c, "am", "final.mdl"))):
            return c
    return None


class Voz:
    def __init__(self, emit, ao_comando, ao_ditado):
        self.emit = emit                    # emit(tipo, dados) para a interface (SSE)
        self.ao_comando = ao_comando        # pedido falado após a palavra-chave
        self.ao_ditado = ao_ditado          # texto do ditado manual (vai para a caixa de texto)
        self.estado = "desligado"
        self.palavra_chave = False
        self.erro = ""
        self._modelo = None
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._ultimo_nivel = 0.0

    # ------------------------------------------------------------------ estado
    def info(self) -> dict:
        disp = self._dispositivo()
        return {"estado": self.estado, "palavra_chave": self.palavra_chave, "erro": self.erro,
                "modelo": NOME_MODELO if caminho_modelo() else None, "local": True, "salva_audio": False,
                "microfone": disp}

    def _set(self, estado, **extra):
        self.estado = estado
        if estado != "erro":
            self.erro = ""
        self.emit("voz", {"estado": estado, "palavra_chave": self.palavra_chave, **extra})

    def _dispositivo(self):
        try:
            import sounddevice as sd
            d = sd.query_devices(kind="input")
            return d.get("name") if d else None
        except Exception:
            return None

    def _carregar(self):
        with self._lock:
            if self._modelo is None:
                cam = caminho_modelo()
                if not cam:
                    raise RuntimeError("Modelo de voz pt-BR não encontrado (vosk-model-small-pt-0.3).")
                from vosk import Model, SetLogLevel
                SetLogLevel(-1)
                self._set("carregando")
                self._modelo = Model(cam)
        return self._modelo

    # ------------------------------------------------------------------ comandos da interface
    def ditar(self, arquivo: str | None = None):
        """Ouve uma frase (ou lê um WAV de teste) e devolve o texto para correção."""
        if self._thread and self._thread.is_alive():
            if self.palavra_chave:  # com a palavra-chave ligada, o botão força a escuta imediata
                self._forcar_ouvir = True
                return
            self.parar()
            return
        self._iniciar("ditado", arquivo)

    def definir_palavra_chave(self, ligar: bool, arquivo: str | None = None):
        self.palavra_chave = bool(ligar)
        self.parar()
        if ligar:
            self._iniciar("palavra", arquivo)
        else:
            self._set("desligado")

    def parar(self):
        self._parar.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=3)
        self._parar.clear()
        if self.estado not in ("erro",):
            self._set("desligado")

    def desligar(self):
        self.palavra_chave = False
        self.parar()

    def _iniciar(self, modo, arquivo):
        self._parar.clear()
        self._forcar_ouvir = False
        self._thread = threading.Thread(target=self._executar, args=(modo, arquivo), daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ captura
    def _blocos_microfone(self):
        import sounddevice as sd
        q: queue.Queue = queue.Queue(maxsize=50)

        def cb(indata, frames, t, status):
            try:
                q.put_nowait(bytes(indata))
            except queue.Full:
                pass
        disp = os.environ.get("SELECKTUS_MIC") or None  # permite escolher (ou simular a falta de) um microfone
        with sd.RawInputStream(samplerate=TAXA, blocksize=4000, dtype="int16", channels=1, callback=cb, device=disp):
            while not self._parar.is_set():
                try:
                    yield q.get(timeout=0.5)
                except queue.Empty:
                    continue

    def _blocos_arquivo(self, caminho):
        with wave.open(caminho, "rb") as w:
            if w.getframerate() != TAXA or w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise RuntimeError("O áudio de teste precisa ser WAV 16 kHz, mono, 16 bits.")
            while not self._parar.is_set():
                d = w.readframes(4000)
                if not d:
                    break
                yield d
        silencio = b"\x00\x00" * 4000
        for _ in range(6):  # fim de frase
            yield silencio

    def _nivel(self, bloco: bytes):
        agora = time.time()
        if agora - self._ultimo_nivel < 0.12:
            return
        self._ultimo_nivel = agora
        n = len(bloco) // 2
        if not n:
            return
        import array
        a = array.array("h", bloco)
        rms = (sum(x * x for x in a[::8]) / max(1, len(a[::8]))) ** 0.5
        self.emit("voz_nivel", {"nivel": round(min(1.0, rms / 6000), 3)})

    def _executar(self, modo, arquivo):
        try:
            modelo = self._carregar()
            from vosk import KaldiRecognizer
            rec = KaldiRecognizer(modelo, TAXA)
            rec.SetWords(True)
            fonte = self._blocos_arquivo(arquivo) if arquivo else self._blocos_microfone()
            if modo == "ditado":
                self._set("ouvindo", modo="ditado")
                self._loop_ditado(rec, fonte)
            else:
                self._set("aguardando")
                self._loop_palavra(rec, fonte)
        except ImportError:
            self.erro = "Componente de voz (Vosk/sounddevice) ausente nesta instalação. Use o modo manual (digitar)."
            self._set("erro", erro=self.erro)
        except Exception as e:  # microfone ausente/ocupado, modelo ausente…
            msg = str(e)
            if "PortAudio" in type(e).__name__ or "device" in msg.lower() or "Error querying device" in msg or "Invalid" in msg:
                msg = "Microfone indisponível: " + msg
            self.erro = msg
            self.palavra_chave = False if "Microfone" in msg else self.palavra_chave
            self._set("erro", erro=msg)

    @staticmethod
    def _resultado(rec, final=False):
        j = json.loads(rec.FinalResult() if final else rec.Result())
        palavras = j.get("result") or []
        conf = sum(p.get("conf", 0) for p in palavras) / len(palavras) if palavras else 0.0
        return (j.get("text") or "").strip(), conf

    def _loop_ditado(self, rec, fonte):
        inicio = time.time()
        for bloco in fonte:
            self._nivel(bloco)
            if rec.AcceptWaveform(bloco):
                texto, conf = self._resultado(rec)
                if texto:
                    self._set("processando")
                    self.ao_ditado(texto, conf)
                    self._set("desligado")
                    return
            else:
                parcial = json.loads(rec.PartialResult()).get("partial", "")
                if parcial:
                    self.emit("voz", {"estado": "ouvindo", "parcial": parcial, "palavra_chave": self.palavra_chave})
            if time.time() - inicio > 15 and not arquivo_modo(fonte):
                break
        texto, conf = self._resultado(rec, final=True)
        if texto:
            self._set("processando")
            self.ao_ditado(texto, conf)
        else:
            self.emit("voz", {"estado": "desligado", "aviso": "Não ouvi nada. Tente de novo mais perto do microfone."})
        self._set("desligado")

    def _loop_palavra(self, rec, fonte):
        esperando_pedido_ate = 0.0
        for bloco in fonte:
            self._nivel(bloco)
            if getattr(self, "_forcar_ouvir", False):
                self._forcar_ouvir = False
                esperando_pedido_ate = time.time() + 8
                self._set("ouvindo", modo="palavra")
            if rec.AcceptWaveform(bloco):
                texto, conf = self._resultado(rec)
                if not texto:
                    continue
                if esperando_pedido_ate and time.time() <= esperando_pedido_ate:
                    esperando_pedido_ate = 0.0
                    self._despachar(texto, conf)
                    continue
                achou, resto = detectar_palavra(texto)
                if achou:
                    if resto:
                        self._despachar(resto, conf, original=texto)
                    else:
                        esperando_pedido_ate = time.time() + 8
                        self._set("ouvindo", modo="palavra")
            else:
                parcial = json.loads(rec.PartialResult()).get("partial", "")
                if parcial and self.estado == "aguardando" and detectar_palavra(parcial)[0]:
                    self._set("ouvindo", modo="palavra", parcial=parcial)
                elif parcial and self.estado == "ouvindo":
                    self.emit("voz", {"estado": "ouvindo", "parcial": parcial, "palavra_chave": True})
            if esperando_pedido_ate and time.time() > esperando_pedido_ate:
                esperando_pedido_ate = 0.0
                self._set("aguardando", aviso="Não ouvi o pedido depois de “Selecktus”.")
        # fim do arquivo de teste: processa o que sobrou
        texto, conf = self._resultado(rec, final=True)
        if texto:
            achou, resto = detectar_palavra(texto)
            if achou and resto:
                self._despachar(resto, conf, original=texto)
        if not self._parar.is_set():
            self._set("desligado")

    def _despachar(self, texto, conf, original=None):
        self._set("processando", texto=texto)
        try:
            self.ao_comando(texto, conf, original or texto)
        finally:
            if self.palavra_chave and not self._parar.is_set():
                self._set("aguardando")


def arquivo_modo(fonte) -> bool:
    return getattr(fonte, "gi_code", None) is not None and fonte.gi_code.co_name == "_blocos_arquivo"
