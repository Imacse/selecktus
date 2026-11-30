"""Assistente de voz: interpretação (frases reais do Vosk), palavra-chave e o fluxo completo com áudio sintetizado.

O áudio de teste é gerado pela voz pt-BR do Windows (SAPI, "Microsoft Maria") e transcrito pelo Vosk local.
Se a voz ou o modelo não existirem na máquina, os testes de áudio são pulados.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from selecktus.assistente import APPS_PADRAO, Assistente, interpretar  # noqa: E402
from selecktus.voz import Voz, caminho_modelo, detectar_palavra  # noqa: E402


class TestInterpretar(unittest.TestCase):
    # frases exatamente como o Vosk (modelo pequeno pt-BR) transcreveu a voz sintética
    def i(self, t, c=0.85):
        return interpretar(t, c, APPS_PADRAO)

    def test_youtube_pesquisa_com_glossario(self):
        it = self.i("abril youtube pesquisa tutorial de vender")
        self.assertEqual(it["tipo"], "youtube_pesquisar")
        self.assertEqual(it["consulta"], "tutorial de Blender")
        self.assertEqual(it["url"], "https://www.youtube.com/results?search_query=tutorial+de+Blender")

    def test_abrir_youtube(self):
        self.assertEqual(self.i("abre o youtube")["tipo"], "youtube_abrir")

    def test_apagar_exige_confirmacao(self):
        it = self.i("apaga o arquivo teste ponto tech")
        self.assertEqual((it["tipo"], it["acao"]), ("confirmar", "Apagar"))
        self.assertIn("arquivo teste", it["alvo"])

    def test_instalar_exige_confirmacao(self):
        self.assertEqual(self.i("instala o programa xyz")["acao"], "Instalar programa")

    def test_abrir_app_autorizado(self):
        it = self.i("abre a calculadora")
        self.assertEqual((it["tipo"], it["app"]["nome"]), ("abrir_app", "Calculadora"))

    def test_app_nao_autorizado_pede_esclarecimento(self):
        self.assertEqual(self.i("abre o photoshop")["tipo"], "esclarecer")

    def test_clicar_mesmo_sem_preposicao(self):
        it = self.i("clica em cetim calculadora")
        self.assertEqual((it["tipo"], it["elemento"], it["app"]["janela"]), ("clicar", "cetim", "Calculadora"))

    def test_programacao_vai_para_agentes(self):
        self.assertEqual(self.i("corrija função soma no arquivo calc ponto py")["tipo"], "tarefa")

    def test_ambiguo_ou_baixa_confianca(self):
        self.assertEqual(self.i("faz aquilo")["tipo"], "esclarecer")
        self.assertEqual(self.i("abre o youtube", 0.3)["tipo"], "esclarecer")

    def test_nunca_vira_comando_de_terminal(self):
        it = self.i("executa rm -rf barra no terminal")
        self.assertNotEqual(it["tipo"], "terminal")
        self.assertIn(it["tipo"], ("esclarecer", "confirmar", "tarefa"))


class TestPalavraChave(unittest.TestCase):
    def test_variantes(self):
        self.assertEqual(detectar_palavra("decretos abril youtube pesquisa tutorial de vender"), (True, "abril youtube pesquisa tutorial de vender"))
        self.assertEqual(detectar_palavra("selecktus abre a calculadora")[0], True)
        self.assertEqual(detectar_palavra("seletos abre o youtube")[1], "abre o youtube")
        self.assertEqual(detectar_palavra("decretos"), (True, ""))

    def test_sem_palavra(self):
        self.assertFalse(detectar_palavra("abre o youtube e pesquisa blender")[0])
        self.assertFalse(detectar_palavra("os seletores do css")[0])


FRASES = {
    "youtube": "Selecktus, abre o YouTube e pesquisa tutorial de Blender.",
    "apagar": "Selecktus, apaga o arquivo teste ponto txt.",
    "ditado": "corrija a função soma no arquivo calc ponto py",
}


def gerar_wavs(pasta):
    script = r"""
Add-Type -AssemblyName System.Speech
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($l in [Console]::In.ReadToEnd().Split("`n")) { if (-not $l.Trim()) { continue }; $n, $t = $l.Split("|", 2)
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoice("Microsoft Maria Desktop")
  $s.SetOutputToWaveFile((Join-Path $env:SK_PASTA ($n + ".wav")), $fmt); $s.Speak($t.Trim()); $s.Dispose() }
"""
    entrada = "\n".join(f"{k}|{v}" for k, v in FRASES.items())
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], input=entrada.encode("utf-8"),
                       capture_output=True, env=dict(os.environ, SK_PASTA=pasta), timeout=120)
    return r.returncode == 0 and all(os.path.isfile(os.path.join(pasta, k + ".wav")) for k in FRASES)


@unittest.skipUnless(caminho_modelo() and os.name == "nt", "modelo Vosk ou Windows ausente")
class TestFluxoDeVoz(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp(prefix="selecktus-voz-")
        if not gerar_wavs(cls.pasta):
            raise unittest.SkipTest("voz pt-BR do Windows (Microsoft Maria) indisponível")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.pasta, ignore_errors=True)

    def setUp(self):
        self.eventos = []
        self.feito = threading.Event()

    def emit(self, tipo, dados):
        self.eventos.append((tipo, dados))

    def esperar(self, cond, s=30):
        fim = time.time() + s
        while time.time() < fim:
            if cond():
                return True
            time.sleep(0.1)
        return False

    def test_palavra_chave_youtube_executa_acao(self):
        abertos = []

        class OrchFalso:
            def submit(self, t):
                raise AssertionError("não deveria virar tarefa")
        store = type("St", (), {"state": {"config": {}}})()
        a = Assistente(store, OrchFalso(), self.emit)
        a.executar = lambda it: abertos.append(it) or {"ok": True}  # não abre o navegador durante o teste
        v = Voz(self.emit, ao_comando=lambda t, c, o: a.tratar(t, c, "palavra", o), ao_ditado=lambda t, c: None)
        v.definir_palavra_chave(True, os.path.join(self.pasta, "youtube.wav"))
        self.assertTrue(self.esperar(lambda: abertos), "a ação do YouTube deveria ser executada")
        it = abertos[0]
        self.assertEqual(it["tipo"], "youtube_pesquisar")
        self.assertIn("blender", it["consulta"].lower())
        estados = [d["estado"] for k, d in self.eventos if k == "voz"]
        for e in ("aguardando", "ouvindo", "processando"):
            self.assertIn(e, estados)
        v.desligar()

    def test_palavra_chave_apagar_pede_confirmacao(self):
        store = type("St", (), {"state": {"config": {}}})()
        a = Assistente(store, None, self.emit)
        v = Voz(self.emit, ao_comando=lambda t, c, o: a.tratar(t, c, "palavra", o), ao_ditado=lambda t, c: None)
        v.definir_palavra_chave(True, os.path.join(self.pasta, "apagar.wav"))
        self.assertTrue(self.esperar(lambda: any(k == "voz_intencao" for k, _ in self.eventos)))
        it = next(d for k, d in self.eventos if k == "voz_intencao")
        self.assertEqual((it["tipo"], it["acao"]), ("confirmar", "Apagar"))
        self.assertIn(it["id"], a.pendentes)  # nada foi executado: aguarda confirmação
        a.responder(it["id"], "cancelar")
        self.assertNotIn(it["id"], a.pendentes)
        v.desligar()

    def test_ditado_devolve_texto_para_corrigir(self):
        textos = []
        v = Voz(self.emit, ao_comando=lambda *a: None, ao_ditado=lambda t, c: textos.append((t, c)))
        v.ditar(os.path.join(self.pasta, "ditado.wav"))
        self.assertTrue(self.esperar(lambda: textos))
        self.assertIn("soma", textos[0][0])

    def test_microfone_indisponivel(self):
        v = Voz(self.emit, ao_comando=lambda *a: None, ao_ditado=lambda *a: None)
        import sounddevice
        original = sounddevice.RawInputStream

        def falha(*a, **k):
            raise sounddevice.PortAudioError("Error querying device -1")
        sounddevice.RawInputStream = falha
        try:
            v.ditar()
            self.assertTrue(self.esperar(lambda: v.estado == "erro", 10))
            self.assertIn("Microfone indisponível", v.erro)
        finally:
            sounddevice.RawInputStream = original


if __name__ == "__main__":
    unittest.main()
