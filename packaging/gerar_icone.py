"""Gera packaging/selecktus.ico a partir de web/icon.svg usando o Edge headless (sem dependências)."""
import os
import struct
import subprocess
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SVG = os.path.join(RAIZ, "web", "icon.svg")
SAIDA = os.path.join(RAIZ, "packaging", "selecktus.ico")
EDGE = next(p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe") if os.path.isfile(p))
TAMANHOS = [16, 24, 32, 48, 64, 128, 256]


def render(tam, pasta):
    html = os.path.join(pasta, f"i{tam}.html")
    with open(SVG, encoding="utf-8") as f:
        svg = f.read().replace("<svg ", f'<svg width="{tam}" height="{tam}" ', 1)
    with open(html, "w", encoding="utf-8") as f:
        f.write(f"<!doctype html><html><body style='margin:0;background:transparent'>{svg}</body></html>")
    png = os.path.join(pasta, f"i{tam}.png")
    subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--default-background-color=00000000",
                    f"--user-data-dir={os.path.join(pasta, 'perfil')}", f"--window-size={tam},{tam}",
                    f"--screenshot={png}", "file:///" + html.replace("\\", "/")], check=True, capture_output=True, timeout=60)
    with open(png, "rb") as f:
        return f.read()


def main():
    with tempfile.TemporaryDirectory() as pasta:
        pngs = [(t, render(t, pasta)) for t in TAMANHOS]
    # ICO com PNGs embutidos (suportado desde o Windows Vista)
    cab = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entradas, dados = b"", b""
    for tam, png in pngs:
        entradas += struct.pack("<BBBBHHII", tam % 256, tam % 256, 0, 0, 1, 32, len(png), offset + len(dados))
        dados += png
    with open(SAIDA, "wb") as f:
        f.write(cab + entradas + dados)
    print("ícone:", SAIDA, os.path.getsize(SAIDA), "bytes")


if __name__ == "__main__":
    sys.exit(main())
