"""El reloj de pruebas (0040): ppm.today fija el «hoy» de user_today(); sin él, es el día de verdad
en la zona horaria de la persona."""

import ast
import pathlib
from datetime import date

from app.db import scalar
from tests.test_cuotas_correcciones import ana  # noqa: F401


def test_sin_ajuste_es_el_dia_de_verdad(ana):
    real = scalar(ana, "SELECT (now() AT TIME ZONE tz)::date FROM res_users WHERE id = %s", (ana.uid,))
    assert scalar(ana, "SELECT user_today()") == real


def test_ppm_today_fija_el_dia(ana):
    ana.execute("SELECT set_config('ppm.today', '2026-11-12', false)")
    assert scalar(ana, "SELECT user_today()") == date(2026, 11, 12)
    ana.execute("SELECT set_config('ppm.today', '', false)")   # vacío vuelve al día de verdad
    assert scalar(ana, "SELECT user_today() = (now() AT TIME ZONE tz)::date FROM res_users WHERE id = %s",
                       (ana.uid,))


# Un solo reloj (orden del backend, fase 4): el día de la persona sale de user_today() en la base.
# En Python solo se toma la hora para instantes (cuándo vence una sesión o un código), y en UTC.
APP = pathlib.Path(__file__).resolve().parent.parent / "app"
SUNAT = {"rates.py"}   # la carga del tipo de cambio sigue el día de Perú, que es cuando publica SUNAT


def test_python_no_decide_el_dia_de_la_persona():
    found = []
    for p in sorted(APP.rglob("*.py")):
        for node in ast.walk(ast.parse(p.read_text(), str(p))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr == "today" and not node.args:              # date.today(), datetime.today()
                found.append(f"{p.name}:{node.lineno}")
            if node.func.attr == "now" and p.name not in SUNAT:
                arg = node.args[0] if node.args else None
                utc = isinstance(arg, ast.Name | ast.Attribute) and ast.unparse(arg) in ("UTC", "dt.UTC")
                if not utc:
                    found.append(f"{p.name}:{node.lineno}")
    assert found == []
