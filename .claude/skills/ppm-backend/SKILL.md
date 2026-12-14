---
name: ppm-backend
description: Cómo se programa y se prueba el backend de PPM (api/). Úsala antes de crear, cambiar o revisar código Python, SQL o migraciones en api/, y antes de abrir un PR que toque api/.
---

# Backend de PPM

PPM es un libro contable de doble partida por dentro. El backend tiene que decir siempre la verdad sobre la plata de la persona: un saldo mal sumado es peor que una pantalla fea. Esta skill dice dónde está lo decidido, qué reglas no se rompen y qué se revisa antes de un PR. No repite las reglas contables: te manda a leerlas en su fuente.

## 1. Lee antes de tocar

1. `CLAUDE.md`: nombres al estilo Odoo, migraciones con dbmate, dataclasses y `Decimal`, Pydantic solo en el borde, psycopg 3 sin ORM, la versión.
2. `docs/modelo-contable.md`: las decisiones con fecha. Busca las de lo que vas a tocar (por su nombre, su tabla o su función SQL). Si el código y el documento no coinciden, manda el documento.
3. `api/db/migrations/`: la forma de la base y la lógica que vive en ella (funciones, disparadores, restricciones y la seguridad por fila). Mucho de lo contable está ahí y no en Python.
4. `api/app/db.py`: cómo se piden las conexiones (`user_transaction`, `anon_transaction`, `admin_transaction`) y cómo se leen las filas (`scalar`, `one`, `rows_as`, `row_as`, `one_as`, `rows_with`).
5. El módulo que vas a tocar y su prueba en `api/tests/`. Los movimientos son el paquete `app/moves/`, partido por tema: su `__init__.py` dice qué hay en cada archivo y en qué orden se apoyan (cada uno usa solo los de antes, sin círculos). Desde fuera se sigue usando `moves.create(...)`; lo nuevo va en el archivo de su tema y, si otro módulo lo usa, se exporta en el `__init__.py`.

Si lo que vas a hacer no está decidido en esas fuentes, **no lo decidas tú**: propón 2 o 3 opciones a Dany, con pros y contras y una analogía, y espera que elija.

## 2. Reglas que no se rompen

**La plata**
- Montos siempre con `Decimal`, nunca `float`; se redondean con la regla del documento (al céntimo, la última parte cierra el redondeo).
- Cada asiento cuadra: debe = haber en moneda base. Lo cuida la base; el código no lo esquiva.
- Un solo reloj: «hoy» es `user_today()` de la base (la zona de la persona, y `ppm.today` en las pruebas), también en la exportación y al elegir un tipo de cambio (el de hoy o el último anterior: `name <= user_today()`). Nunca `date.today()` ni `datetime.now()` para decidir algo de la persona. En Python solo se toma la hora para un instante (cuándo vence una sesión o un código), y en UTC: `datetime.now(UTC)`. La excepción es la carga del tipo de cambio en `rates.py`, que sigue el día de Perú de SUNAT. Lo vigila `tests/test_reloj.py`, y ruff marca los relojes sin zona (DTZ).

**La base**
- La seguridad por fila decide qué ve cada persona: toda consulta de datos de una persona va dentro de `user_transaction(user_id)`.
- Las reglas que tienen que valer siempre (cuadre, cierre, no borrar lo conciliado) van en la base, con restricciones o funciones, no solo en Python.
- Migraciones solo nuevas: `api/db/migrations/NNNN_nombre.sql`, con `-- migrate:up` y `-- migrate:down`. Nunca se edita una que ya está en main.

**El SQL**
- Solo se arma con texto fijo y parámetros (`%s`, `%(nombre)s`). Lo que viene de la persona nunca entra pegado en el texto.
- Un pedazo de SQL compartido (`_PLATA`, `is_money("a")`) se anota como `LiteralString`; pyright revisa que nunca entre texto armado en tiempo de ejecución.
- Un nombre de tabla o columna que sale del catálogo va con `psycopg.sql.Identifier`, nunca entre comillas a mano.
- Una consulta que siempre devuelve una fila (un agregado, `user_today()`, la fila de la persona) se lee con `one(conn, ...)`, o con `scalar(conn, ...)` si es un solo valor: si no vino ninguna, el error es claro y no un `TypeError`.

**Las filas, por su nombre**
- Una fila con varias columnas se lee en su dataclass: `rows_as(conn, Clase, sql, params)` (todas), `row_as` (una o `None`) y `one_as` (una, y si no vino es un error). Las columnas del SELECT llevan el nombre del campo (`trim(c.name) AS currency`).
- Si hay que calcular algo al armarla, `rows_with(conn, hacer, sql, params)` le pasa las columnas por nombre a una función.
- Una fila corta se desempaca con nombres: `partner, account = row`, `(name,) = row`.
- Nunca `r[7]` ni `.fetchone()[0]`: lo vigila `tests/test_filas.py`.
- Lo que puede no venir se revisa antes de usarlo (`if row is None: raise AccountError(404, ...)`); pyright avisa si falta.

**Los errores**
- Lo que ve la persona va en sus palabras, con la voz de `design-system/README.md`: `AccountError(400, "Elige la cuenta de donde sale")`. Nunca «Debe/Haber», «asiento» ni el nombre de una tabla.
- Todo error para la persona es un `PPMError` (`app/errors.py`) o una de sus hijas (`AccountError`, `RateError`, `CurrencyError`, los de `auth`…), con su código HTTP y su mensaje **donde se lanza**. Un solo traductor en `main.py` lo convierte en `{"detail": mensaje}`. Las rutas no atrapan errores para traducirlos (lo vigila `tests/test_errores.py`); solo atrapan los que cambian lo que hacen, como volver a una página con aviso en el inicio con Google. Fuera, a propósito: OAuth (`OAuthError`, `BadClient`), que responde con el formato del estándar.
- Nada de `assert` en `app/`: con `python -O` desaparece. Si algo «no puede pasar», `raise RuntimeError(...)` diciendo qué.
- Lo que nadie previó no se atrapa en la ruta: `app/registro.py` lo registra con la traza y el código del pedido, y la persona recibe ese código para avisar. Para buscarlo: `docker compose logs api | grep CODIGO`. Si necesitas dejar un aviso, usa un registro `ppm.<tema>` (`logging.getLogger("ppm.rates")`): sale en JSON y con el código del pedido. Nunca registres lo que la persona escribió, ni montos, ni la sesión.
- Un `except Exception` solo donde de verdad se quiere seguir (un PDF ilegible no frena el resto), con `# noqa: BLE001 — por qué`.

**El código**
- Lógica en funciones y dataclasses de Python; Pydantic solo en `app/routes/`, para lo que entra y sale de la API.
- Cada `# noqa` o `# type: ignore` lleva el motivo al lado. Sin motivo, no se acepta.
- Comentarios y textos en español, con las palabras de la gente; nombres de código en inglés, al estilo Odoo.

## 3. Cómo se prueba

Todo corre en Docker, contra PostgreSQL real; Node no está en la máquina de Dany.

- **Cada cambio de comportamiento lleva su prueba** en `api/tests/`, y cada mensaje de error que ve la persona se prueba con su texto exacto.
- **Una prueba prepara sus propios datos**; no depende de lo que dejaron otras.
- **El contrato** (`tests/test_contrato.py`): la foto de la forma de la API. Si la cambiaste a propósito, `PPM_CONTRATO=actualizar` y el cambio queda en el diff del PR.
- **El golden master** (`tests/test_golden_master.py`, fotos en `tests/golden/`): las respuestas de Gabi tienen que salir idénticas. Se actualiza solo a propósito (`PPM_GOLDEN=actualizar`), explicando en el PR qué foto cambió y por qué.
- **Los cálculos puros** (repartos, cuotas, redondeos) se prueban con Hypothesis (`tests/test_invariantes_calculos.py`). **El libro** se prueba con la máquina de estados de `tests/test_invariantes_libro.py`, que compara PPM con un cuaderno de lápiz después de cada paso; si cambias una regla contable, cambia el cuaderno igual. Para buscar más a fondo: `PPM_HYPOTHESIS=largo`.
- **Medir antes de optimizar** (`tests/medir.py`, a mano): siembra una base aparte con 5 años de uso y mide cada lectura del golden master, con las consultas que más tardan (pg_stat_statements). Los comandos están en `docker-compose.medir.yml`. Antes de agregar un índice, mira el plan (`EXPLAIN ANALYZE`): en PPM lo lento suele ser una función que se repite por cada apunte (el último corte, si una cuenta cuenta para el presupuesto) y se arregla calculándola una vez (`WITH ... AS MATERIALIZED`), no con un índice.
- **Mutation testing** (mutmut, a mano y no en el CI) sobre `app/moves/`, `partners.py` y `loans.py`. Con 3 procesos (`--max-children 3`) y un tope de memoria al contenedor; con 4 se agota la máquina. Antes de creerle a un «muerto», mira que la prueba falle por el mutante y no por otra cosa.

## 4. Qué revisar antes del PR

```bash
cd api
uv run ruff check .          # estilo y errores comunes; sin formateador: el código alinea a propósito
uv run pyright               # tipos y SQL solo de texto fijo
uv run pytest -W error       # toda la suite, con los avisos como errores
```

El CI corre los tres; si uno falla, el PR no entra.

- La versión sube según `CLAUDE.md`, en los 4 lugares.
- La decisión nueva quedó en `docs/modelo-contable.md`, con su fecha y su fila en la bitácora, en este mismo PR.
- Si cambió la forma de la API, el contrato está actualizado y la web regeneró sus tipos (`pnpm gen:api`).
- Si tocaste una regla contable, la prueba de Hypothesis y el cuaderno la reflejan.

## 5. Cómo hablarle a Dany

Dany no es backend. Explica cada decisión con una analogía antes de proponerla, no avances sin su confirmación y, cuando haya opciones, muéstralas con sus pros y contras para que él elija.
