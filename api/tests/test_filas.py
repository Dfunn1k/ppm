"""Las filas se leen por su nombre (orden del backend, fase 2b).

Una fila leída por posición (`r[7]`) se rompe sin aviso cuando alguien agrega una columna en el
medio del SELECT. Estas guardias miran el código de `app/` y no dejan que vuelvan.
"""

import ast
import pathlib

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
ROW_NAMES = {"r", "row", "x"}   # los nombres que se usaban para una fila de la base


def _sources() -> list[tuple[str, ast.AST]]:
    return [(p.name, ast.parse(p.read_text(), str(p))) for p in sorted(APP.rglob("*.py"))]


def test_no_se_indexa_lo_que_devuelve_la_base():
    """`conn.execute(...).fetchone()[0]` se escribe `scalar(conn, ...)`: si no vino fila, el error es claro."""
    found = [
        f"{name}:{node.lineno}"
        for name, tree in _sources()
        for node in ast.walk(tree)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute) and node.value.func.attr in ("fetchone", "fetchall")
    ]
    assert found == []


def test_una_fila_no_se_lee_por_posicion():
    """`r[3]` no dice qué es; se lee con `rows_as`, `row_as`, `one_as` o desempacando con nombres."""
    found = [
        f"{name}:{node.lineno}"
        for name, tree in _sources()
        for node in ast.walk(tree)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in ROW_NAMES
        and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int)
    ]
    assert found == []
