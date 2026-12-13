"""El contrato de la API: la foto de su forma (rutas, parámetros, respuestas y sus tipos).

Analogía: los enchufes de la casa. Al remodelar por dentro (separar capas, mover funciones), los
enchufes tienen que quedar donde estaban: la web depende de ellos (web/src/api/schema.d.ts). Si esta
prueba falla y el cambio no era a propósito, algo se movió sin querer. Si era a propósito (una ruta o
un campo nuevo), se actualiza la foto y el cambio queda a la vista en el diff del PR:

    PPM_CONTRATO=actualizar uv run pytest tests/test_contrato.py
"""

import json
import os
from pathlib import Path

from app.main import app

FOTO = Path(__file__).parent / "contrato" / "openapi.json"


def contrato() -> dict:
    c = app.openapi()
    c["info"] = {**c["info"], "version": "x"}   # la versión sube en cada PR: no es parte de la forma
    return c


def test_la_forma_de_la_api_no_cambia_sin_querer():
    actual = json.dumps(contrato(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if os.environ.get("PPM_CONTRATO") == "actualizar":
        FOTO.write_text(actual, encoding="utf-8")
    guardada = FOTO.read_text(encoding="utf-8")
    if actual != guardada:
        a, g = json.loads(actual), json.loads(guardada)
        nuevas, quitadas = sorted(set(a["paths"]) - set(g["paths"])), sorted(set(g["paths"]) - set(a["paths"]))
        cambiadas = sorted(p for p in set(a["paths"]) & set(g["paths"]) if a["paths"][p] != g["paths"][p])
        esquemas = sorted(k for k in set(a["components"]["schemas"]) | set(g["components"]["schemas"])
                          if a["components"]["schemas"].get(k) != g["components"]["schemas"].get(k))
        raise AssertionError(
            "La forma de la API cambió. Si fue a propósito: PPM_CONTRATO=actualizar uv run pytest tests/test_contrato.py\n"
            f"Rutas nuevas: {nuevas}\nRutas quitadas: {quitadas}\nRutas cambiadas: {cambiadas}\nEsquemas cambiados: {esquemas}")
