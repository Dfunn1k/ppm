"""La fuente de los títulos: Bricolage Grotesque con el tamaño óptico fijo (auditoría 21-dic-2026).

Bricolage ajusta la letra al tamaño en que se ve (el eje «opsz», de 12 a 96). Ese ajuste dobla lo que pesa
el archivo, y los títulos de PPM van de 20 a 84 px: se fija en 40, el corte de título que eligió Dany
(boceto Caso46, opción C), y se deja el peso entre 600 y 800, los que usan los títulos. Google Fonts no
fija ejes, así que se hace aquí con fontTools, partiendo de la variable completa de Google.

Se corre a mano, solo si cambia la fuente o el corte, y los archivos quedan en el repo:

    docker run --rm -v "$PWD/web:/web" -w /web python:3.12-slim \
      sh -c "pip -q install fonttools brotli && python -I scripts/fuente-titulos.py"
"""

import io
import re
import urllib.request

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OPSZ = 40
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
CSS = "https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,200..800"


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"user-agent": UA})) as r:
        return r.read()


css = get(CSS).decode()
for subset in ("latin", "latin-ext"):
    block = re.search(r"/\* " + subset + r" \*/\s*@font-face \{(.*?)\}", css, re.S)
    if block is None:
        raise RuntimeError(f"Google Fonts no devolvió el pedazo {subset}")
    url = re.search(r"url\((https:[^)]+)\)", block.group(1))
    if url is None:
        raise RuntimeError(f"Sin archivo para {subset}")
    font = TTFont(io.BytesIO(get(url.group(1))))
    font = instantiateVariableFont(font, {"opsz": OPSZ, "wght": (600, 800)})
    font.flavor = "woff2"
    font.save(f"src/assets/fonts/bricolage-titulos-{subset}.woff2")
    print(subset, "listo")
