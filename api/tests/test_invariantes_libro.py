"""Las reglas contables del libro, con historias inventadas (Hypothesis, máquina de estados).

Analogía: dos contadores llevan la misma caja. Uno es PPM; el otro es un cuaderno de lápiz que solo
sabe sumar y restar (el «modelo»). Hypothesis inventa una historia de una persona (gastos, ingresos,
transferencias, préstamos, cobros, plata que guarda de otro, compras en cuotas, por confirmar,
ediciones y borrados, en cualquier orden) y, después de cada paso, se comparan los dos cuadernos y se
revisan las reglas que nunca pueden romperse:

1. Cada asiento cuadra: lo que entra es igual a lo que sale.
2. El saldo de cada cuenta, lo que te debe cada persona, lo que le debes y lo que le guardas son lo
   que dice el cuaderno de lápiz.
3. Lo que realmente tienes (en libros) es lo que tenías al empezar, más lo ganado, menos lo gastado
   según los reportes: el patrimonio solo cambia por ingresos y gastos.
4. Las pantallas no se contradicen: Personas, Cuentas y el reporte de Personas dan las mismas cifras.
5. Lo que PPM rechaza no deja rastro, y editar sin cambiar nada no cambia nada.
6. Al final se borra todo, en orden inverso, y cada cuenta vuelve a su saldo inicial.

Si una historia rompe una regla, Hypothesis la achica hasta la más corta que la rompe y la imprime
paso a paso. Hoy es siempre el 15 jun 2026 (el reloj de pruebas, como en el golden master), y los
dólares llevan su tipo de cambio escrito, para no depender de la base.

Para buscar más a fondo (tarda varios minutos): PPM_HYPOTHESIS=largo uv run pytest tests/test_invariantes_libro.py
"""

import datetime as dt
import os
import uuid
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal

import psycopg
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import Bundle, RuleBasedStateMachine, consumes, invariant, multiple, rule, run_state_machine_as_test

import app.db
from app.main import app as api
from tests.conftest import owner_url

HOY = dt.date(2026, 6, 15)
PREFIJO = f"invariantes-{uuid.uuid4().hex[:8]}"
CERO = Decimal("0.00")
CENT = Decimal("0.01")
LARGO = os.environ.get("PPM_HYPOTHESIS") == "largo"

montos = st.decimals(min_value=Decimal("0.50"), max_value=Decimal("3000"), places=2)
# Los bordes salen a propósito: lo de hoy (el último día que cuentan los reportes) y el primer día
fechas = st.one_of(st.just(HOY), st.just(dt.date(2026, 1, 5)),
                   st.dates(min_value=dt.date(2026, 1, 5), max_value=HOY)).map(dt.date.isoformat)
tasas = st.decimals(min_value=Decimal("3.400"), max_value=Decimal("4.000"), places=3)


def junto(*efectos: Counter) -> Counter:
    """Suma efectos sin perder los negativos (el «+» de Counter los descarta)."""
    total: Counter = Counter()
    for e in efectos:
        total.update(e)
    return total


def redondo(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


@pytest.fixture(scope="module")
def reloj():
    """Hoy fijo en cada sesión de la API; al terminar, se borran las personas que se crearon."""
    mp = pytest.MonkeyPatch()
    original = app.db.act_as_user

    def con_reloj(conn: psycopg.Connection, user_id: int) -> None:
        original(conn, user_id)
        conn.execute("SELECT set_config('ppm.today', %s, true)", (HOY.isoformat(),))

    mp.setattr(app.db, "act_as_user", con_reloj)
    try:
        yield
    finally:
        mp.undo()
        with psycopg.connect(owner_url(), autocommit=True) as c:
            c.execute("DELETE FROM res_users WHERE login LIKE %s", (PREFIJO + "%",))


# --- La persona y su cuaderno de lápiz ----------------------------------------------------------------

class Libro(RuleBasedStateMachine):
    """Una persona nueva por historia, con efectivo, dos bancos en soles, uno en dólares, una tarjeta y
    tres personas. Cada movimiento vivo guarda su efecto en el cuaderno (un Counter de claves a montos);
    lo esperado es la suma de los efectos de los confirmados."""

    movs = Bundle("movs")

    def __init__(self) -> None:
        super().__init__()
        self.c = TestClient(api)
        correo = f"{PREFIJO}-{uuid.uuid4().hex[:10]}@prueba.ppm"
        self.ok(self.c.post("/auth/signup", json={"name": "Inés Prueba", "email": correo,
                                                  "password": "pan-para-mayo-2026"}), "crear la cuenta")
        self.ok(self.c.post("/me/setup", json={"country": "PE", "other_currencies": ["USD"]}), "configurar")
        self.uid = self.c.get("/me").json()["id"]
        bancos = {b["name"]: b["id"] for b in self.c.get("/catalog").json()["banks"]}
        self.cat = [k["id"] for g in self.c.get("/categories", params={"kind": "expense"}).json()["groups"]
                    for k in g["children"]][:4]
        self.cat_ingreso = self.c.get("/categories", params={"kind": "income"}).json()["groups"][0]["children"][0]["id"]

        self.efectivo = self.c.get("/accounts").json()["have"][0]["id"]
        self.ok(self.c.put(f"/accounts/{self.efectivo}/opening", json={"amount": "500", "date": "2026-01-02"}), "efectivo")
        self.banco = self.post("/accounts/bank", {"name": "Banco uno", "currency": "PEN", "bank_id": bancos["BCP"],
                                                  "opening": {"amount": "3000", "date": "2026-01-02"}})["account"]["id"]
        self.banco2 = self.post("/accounts/bank", {"name": "Banco dos", "currency": "PEN", "bank_id": bancos["BBVA"],
                                                   "opening": {"amount": "1000", "date": "2026-01-02"}})["account"]["id"]
        self.dolares = self.post("/accounts/bank", {"name": "Dólares", "currency": "USD", "bank_id": bancos["BBVA"],
                                                    "opening": {"amount": "200", "date": "2026-01-02", "rate": "3.70"}})["account"]["id"]
        self.tarjeta = self.post("/cards", {"name": "Tarjeta", "closing_day": 20, "credit_limit": "50000"})["account"]["id"]
        self.soles = [self.efectivo, self.banco, self.banco2]
        self.personas = [self.post("/partners", {"name": n})["id"] for n in ("Ana Uno", "Beto Dos", "Ceci Tres")]

        # Lo de partida: cada cuenta con su saldo inicial (en su moneda y en libros)
        self.inicial = Counter({("monto", self.efectivo): Decimal("500"), ("libros", self.efectivo): Decimal("500"),
                                ("monto", self.banco): Decimal("3000"), ("libros", self.banco): Decimal("3000"),
                                ("monto", self.banco2): Decimal("1000"), ("libros", self.banco2): Decimal("1000"),
                                ("monto", self.dolares): Decimal("200"), ("libros", self.dolares): Decimal("740.00")})
        self.patrimonio_inicial = Decimal("5240.00")
        self.vivos: dict[int, dict] = {}       # id → {cuerpo, efecto, por_confirmar, orden}
        self.orden = 0
        # Lo que se pagó (o cobró) con cada persona, por fecha, y si después llegó una deuda con fecha
        # anterior (al pago, o a la deuda que ya estaba a medias): ahí el pago no se vuelve a repartir
        # (ver lo_abierto_suma_la_deuda)
        self.ultimo_pago: dict[tuple, str] = {}
        self.desordenado: set[tuple] = set()
        self.foto_inicial = self.foto()

    # --- Hablar con la API ---------------------------------------------------------------------------

    def ok(self, r, que: str) -> dict:
        assert r.status_code in (200, 201, 204), f"{que}: {r.status_code} {r.text}"
        return r.json() if r.content else {}

    def post(self, url: str, body: dict) -> dict:
        return self.ok(self.c.post(url, json=body), url)

    def foto(self) -> tuple:
        """Lo que la persona ve de su plata: para comprobar que algo no cambió nada."""
        return (self.c.get("/accounts").json(), self.c.get("/partners/overview").json())

    def rechazado(self, r, que: str) -> None:
        assert 400 <= r.status_code < 500, f"{que}: tenía que rechazarse y dio {r.status_code} {r.text}"

    def mas_antigua_que_la_empezada(self, lado: tuple, fecha: str) -> bool:
        """Si ya hay una deuda pagada a medias con una fecha posterior: el próximo pago va a la nueva."""
        clave, p = lado
        items = self.c.get(f"/partners/{p}").json()["owes_me" if clave == "cobrar" else "i_owe"]
        return any(i["date"] > fecha and CERO < Decimal(i["open"]) < Decimal(i["amount"]) for i in items)

    def registrar(self, cuerpo: dict, efecto: Counter):
        for (clave, *quien), v in efecto.items():
            if clave in ("cobrar", "pagar") and v > 0 and self.mas_antigua_que_la_empezada((clave, *quien), cuerpo["date"]):
                self.desordenado.add((clave, *quien))
        r = self.c.post("/moves", json=cuerpo)
        mid = self.ok(r, f"registrar {cuerpo}")["summary"]["id"]
        for (clave, *quien), v in efecto.items():
            if clave in ("cobrar", "pagar") and v < 0:
                lado = (clave, *quien)
                self.ultimo_pago[lado] = max(self.ultimo_pago.get(lado, str(cuerpo["date"])), str(cuerpo["date"]))
            elif clave in ("cobrar", "pagar") and v > 0 and cuerpo["date"] < self.ultimo_pago.get((clave, *quien), ""):
                self.desordenado.add((clave, *quien))
        self.orden += 1
        self.vivos[mid] = {"cuerpo": cuerpo, "efecto": efecto, "por_confirmar": cuerpo.get("pending", False),
                           "orden": self.orden}
        return mid

    def esperado(self) -> Counter:
        total = Counter(self.inicial)
        for m in self.vivos.values():
            if not m["por_confirmar"]:
                total.update(m["efecto"])
        return total

    def cobrar(self, p: int) -> Decimal:
        return Decimal(self.esperado()[("cobrar", p)])   # el cuaderno suma Decimal; Counter no lo dice

    # --- Los efectos en el cuaderno de lápiz ----------------------------------------------------------

    def dinero(self, cuenta: int, monto: Decimal, libros: Decimal | None = None) -> Counter:
        return Counter({("monto", cuenta): monto, ("libros", cuenta): monto if libros is None else libros})

    # --- Lo que hace la persona ----------------------------------------------------------------------

    @rule(target=movs, cuenta=st.integers(0, 2), partes=st.lists(montos, min_size=1, max_size=3), fecha=fechas,
          por_confirmar=st.booleans())
    def gasto(self, cuenta, partes, fecha, por_confirmar):
        acc = self.soles[cuenta]
        total = sum(partes, Decimal(0))
        cuerpo = {"kind": "expense", "account_id": acc, "amount": str(total), "date": fecha, "pending": por_confirmar,
                  "splits": [{"category_id": self.cat[i], "amount": str(a)} for i, a in enumerate(partes)]}
        return self.registrar(cuerpo, self.dinero(acc, -total))

    @rule(target=movs, monto=montos, tasa=tasas, fecha=fechas)
    def gasto_en_dolares(self, monto, tasa, fecha):
        cuerpo = {"kind": "expense", "account_id": self.dolares, "amount": str(monto), "rate": str(tasa), "date": fecha,
                  "splits": [{"category_id": self.cat[0], "amount": str(monto)}]}
        return self.registrar(cuerpo, self.dinero(self.dolares, -monto, -redondo(monto * tasa)))

    @rule(target=movs, cuenta=st.integers(0, 2), monto=montos, fecha=fechas)
    def ingreso(self, cuenta, monto, fecha):
        acc = self.soles[cuenta]
        cuerpo = {"kind": "income", "account_id": acc, "amount": str(monto), "date": fecha,
                  "splits": [{"category_id": self.cat_ingreso, "amount": str(monto)}]}
        return self.registrar(cuerpo, self.dinero(acc, monto))

    @rule(target=movs, de=st.integers(0, 2), a=st.integers(0, 2), monto=montos, fecha=fechas)
    def transferencia(self, de, a, monto, fecha):
        if de == a:
            a = (a + 1) % 3
        origen, destino = self.soles[de], self.soles[a]
        cuerpo = {"kind": "transfer", "account_id": origen, "to_account_id": destino, "amount": str(monto), "date": fecha}
        return self.registrar(cuerpo, junto(self.dinero(origen, -monto), self.dinero(destino, monto)))

    @rule(target=movs, monto=montos, fecha=fechas, ref=st.sampled_from(["Por cobrar", "Lo clasifico luego"]))
    def por_clasificar(self, monto, fecha, ref):
        cuerpo = {"kind": "expense", "account_id": self.efectivo, "amount": str(monto), "date": fecha, "later": True, "ref": ref}
        return self.registrar(cuerpo, self.dinero(self.efectivo, -monto))

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), monto=montos, fecha=fechas)
    def prestar(self, quien, cuenta, monto, fecha):
        p, acc = self.personas[quien], self.soles[cuenta]
        cuerpo = {"kind": "lend", "account_id": acc, "partner_id": p, "amount": str(monto), "date": fecha}
        return self.registrar(cuerpo, junto(self.dinero(acc, -monto), Counter({("cobrar", p): monto})))

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), parte=st.floats(0.05, 1.0), fecha=fechas)
    def cobrar_lo_que_debe(self, quien, cuenta, parte, fecha):
        p, acc = self.personas[quien], self.soles[cuenta]
        debe = self.cobrar(p)
        monto = redondo(debe * Decimal(str(round(parte, 2))))
        if monto <= 0:      # no te debe nada: cobrar se rechaza y no deja rastro
            antes = self.foto()
            self.rechazado(self.c.post("/moves", json={"kind": "collect", "account_id": acc, "partner_id": p,
                                                       "amount": "10.00", "date": fecha}), "cobrar sin deuda")
            assert self.foto() == antes, "un cobro rechazado cambió algo"
            return None
        cuerpo = {"kind": "collect", "account_id": acc, "partner_id": p, "amount": str(monto), "date": fecha}
        return self.registrar(cuerpo, junto(self.dinero(acc, monto), Counter({("cobrar", p): -monto})))

    @rule(quien=st.integers(0, 2), extra=st.decimals(min_value=CENT, max_value=Decimal("500"), places=2))
    def cobrar_de_mas_se_rechaza(self, quien, extra):
        p = self.personas[quien]
        antes = self.foto()
        monto = max(self.cobrar(p), CERO) + extra
        self.rechazado(self.c.post("/moves", json={"kind": "collect", "account_id": self.banco, "partner_id": p,
                                                   "amount": str(monto), "date": HOY.isoformat()}), "cobrar de más")
        assert self.foto() == antes, "un cobro rechazado cambió algo"

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), mio=montos, suyo=montos, fecha=fechas)
    def gasto_compartido(self, quien, cuenta, mio, suyo, fecha):
        p, acc = self.personas[quien], self.soles[cuenta]
        cuerpo = {"kind": "expense", "account_id": acc, "amount": str(mio + suyo), "date": fecha,
                  "splits": [{"category_id": self.cat[1], "amount": str(mio)}, {"partner_id": p, "amount": str(suyo)}]}
        return self.registrar(cuerpo, junto(self.dinero(acc, -(mio + suyo)), Counter({("cobrar", p): suyo})))

    @rule(target=movs, quien=st.integers(0, 2), monto=montos, fecha=fechas)
    def lo_pago_otra_persona(self, quien, monto, fecha):
        p = self.personas[quien]
        cuerpo = {"kind": "expense", "paid_by_partner_id": p, "amount": str(monto), "date": fecha,
                  "splits": [{"category_id": self.cat[2], "amount": str(monto)}]}
        return self.registrar(cuerpo, Counter({("pagar", p): monto}))

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), le_preste=montos, me_pago=montos, fecha=fechas)
    def nos_debemos_los_dos(self, quien, cuenta, le_preste, me_pago, fecha):
        """La misma persona te debe y tú le debes (el neto es la resta): le prestas y ella paga algo tuyo."""
        p, acc = self.personas[quien], self.soles[cuenta]
        a = self.registrar({"kind": "lend", "account_id": acc, "partner_id": p, "amount": str(le_preste), "date": fecha},
                           junto(self.dinero(acc, -le_preste), Counter({("cobrar", p): le_preste})))
        b = self.registrar({"kind": "expense", "paid_by_partner_id": p, "amount": str(me_pago), "date": fecha,
                            "splits": [{"category_id": self.cat[2], "amount": str(me_pago)}]},
                           Counter({("pagar", p): me_pago}))
        return multiple(a, b)

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), parte=st.floats(0.05, 1.0), fecha=fechas)
    def pagarle_lo_que_debo(self, quien, cuenta, parte, fecha):
        p, acc = self.personas[quien], self.soles[cuenta]
        antes = []
        if self.esperado()[("pagar", p)] <= 0:   # si no le debes nada, primero algo que pagó por ti
            antes.append(self.lo_pago_otra_persona(quien, Decimal("80.00"), fecha))
        monto = redondo(self.esperado()[("pagar", p)] * Decimal(str(round(parte, 2))))
        if monto <= 0:
            return multiple(*antes)
        cuerpo = {"kind": "repay", "account_id": acc, "partner_id": p, "amount": str(monto), "date": fecha}
        return multiple(*antes, self.registrar(cuerpo, junto(self.dinero(acc, -monto), Counter({("pagar", p): -monto}))))

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), monto=montos, fecha=fechas)
    def guardarle_plata(self, quien, cuenta, monto, fecha):
        p, acc = self.personas[quien], self.soles[cuenta]
        cuerpo = {"kind": "custody_in", "account_id": acc, "partner_id": p, "amount": str(monto), "date": fecha}
        return self.registrar(cuerpo, junto(self.dinero(acc, monto), Counter({("guardo", p): monto})))

    @rule(target=movs, quien=st.integers(0, 2), cuenta=st.integers(0, 2), parte=st.floats(0.05, 1.0), fecha=fechas)
    def devolverle_su_plata(self, quien, cuenta, parte, fecha):
        p, acc = self.personas[quien], self.soles[cuenta]
        antes = []
        if self.esperado()[("guardo", p)] <= 0:  # si no le guardas nada, primero te da algo para guardar
            antes.append(self.guardarle_plata(quien, cuenta, Decimal("80.00"), fecha))
        monto = redondo(self.esperado()[("guardo", p)] * Decimal(str(round(parte, 2))))
        if monto <= 0:
            return multiple(*antes)
        cuerpo = {"kind": "custody_out", "account_id": acc, "partner_id": p, "amount": str(monto), "date": fecha}
        return multiple(*antes, self.registrar(cuerpo, junto(self.dinero(acc, -monto), Counter({("guardo", p): -monto}))))

    @rule(target=movs, monto=montos, cuotas=st.one_of(st.none(), st.integers(2, 12)), fecha=fechas,
          interes=st.one_of(st.none(), st.decimals(min_value=Decimal("0.01"), max_value=Decimal("40"), places=2)))
    def compra_con_tarjeta(self, monto, cuotas, fecha, interes):
        cuerpo = {"kind": "expense", "account_id": self.tarjeta, "amount": str(monto), "date": fecha,
                  "splits": [{"category_id": self.cat[3], "amount": str(monto)}]}
        if cuotas:
            cuerpo["installments"] = cuotas
            if redondo(monto / cuotas) <= 0 or redondo(monto / cuotas) * (cuotas - 1) >= monto:   # alguna en cero
                antes = self.foto()
                r = self.c.post("/moves", json=cuerpo)
                assert (r.status_code, r.json()["detail"]) == (400, "Es muy poco para pagarlo en tantas cuotas")
                assert self.foto() == antes, "una compra en cuotas rechazada cambió algo"
                return None
            if interes is not None:       # la cuota del banco: debes todas, con su interés
                cuota = redondo(monto / cuotas) + interes
                cuerpo["installment_amount"] = str(cuota)
                return self.registrar(cuerpo, Counter({("tarjeta",): cuota * cuotas}))
        return self.registrar(cuerpo, Counter({("tarjeta",): monto}))

    @rule(target=movs, mid=movs, cuenta=st.integers(0, 2), parte=st.integers(1, 100), ahorro=st.integers(0, 100),
          modo=st.sampled_from(["next", "fewer", "smaller"]))
    def pago_dirigido_a_las_cuotas(self, mid, cuenta, parte, ahorro, modo):
        """Pagas una parte de lo que falta; con interés, el banco además deja de cobrar algo. La tarjeta
        baja por las dos cosas y tu cuenta, solo por lo que pagaste."""
        m = self.vivos.get(mid) if mid is not None else None
        if m is None or "installments" not in m["cuerpo"]:
            return None
        plan = self.ok(self.c.get(f"/moves/{mid}"), f"ver {mid}")["plan"]
        if not plan["can_prepay"]:
            return None
        falta, acc = Decimal(plan["remaining"]), self.soles[cuenta]
        monto = max(Decimal("0.01"), redondo(falta * parte / 100))
        cuerpo = {"amount": str(monto), "account_id": acc, "mode": modo, "date": HOY.isoformat(), "bills_current": False}
        menos = CERO
        if plan["has_interest"] and modo != "next":
            sobra = sum((Decimal(x["principal"]) for x in plan["lines"]), CERO) - Decimal(plan["price"])
            menos = redondo(min(sobra, falta - monto) * ahorro / 100)
            cuerpo["remaining"] = str(falta - monto - menos)
        antes = self.foto()
        r = self.c.post(f"/plans/{plan['plan_id']}/prepay", json=cuerpo)
        if r.status_code == 400:
            assert r.json()["detail"] == "Es muy poco para repartirlo entre tantas cuotas", r.text
            assert self.foto() == antes, "un pago dirigido rechazado cambió algo"
            return None
        despues = self.ok(r, f"pago dirigido {cuerpo}")["plan"]
        assert Decimal(despues["remaining"]) == falta - monto - menos
        conocidos = {x["move_id"] for x in plan["prepayments"]}
        (nuevo,) = (x["move_id"] for x in despues["prepayments"] if x["move_id"] not in conocidos)
        self.orden += 1
        self.vivos[nuevo] = {"cuerpo": {"kind": "prepay", "compra": mid}, "por_confirmar": False, "orden": self.orden,
                             "efecto": junto(self.dinero(acc, -monto), Counter({("tarjeta",): -(monto + menos)}))}
        return nuevo

    @rule(target=movs, cuenta=st.integers(0, 2), monto=montos, fecha=fechas)
    def pagar_la_tarjeta(self, cuenta, monto, fecha):
        acc = self.soles[cuenta]
        cuerpo = {"kind": "transfer", "account_id": acc, "to_account_id": self.tarjeta, "amount": str(monto), "date": fecha}
        return self.registrar(cuerpo, junto(self.dinero(acc, -monto), Counter({("tarjeta",): -monto})))

    @rule(target=movs, cuenta=st.integers(0, 2), monto=st.decimals(min_value=Decimal("12"), max_value=Decimal("3000"), places=2),
          meses=st.integers(2, 12),
          inicio=st.dates(min_value=dt.date(2026, 1, 5), max_value=HOY))
    def gasto_repartido(self, cuenta, monto, meses, inicio):
        acc = self.soles[cuenta]
        cuerpo = {"kind": "expense", "account_id": acc, "amount": str(monto), "date": inicio.isoformat(),
                  "splits": [{"category_id": self.cat[0], "amount": str(monto)}],
                  "deferral": {"method": "months", "months": meses}}
        return self.registrar(cuerpo, self.dinero(acc, -monto))

    # --- Cambiar lo que ya está ----------------------------------------------------------------------

    @rule(mid=movs, monto=montos)
    def editar_el_monto(self, mid, monto):
        m = self.vivos.get(mid) if mid is not None else None
        if m is None or m["cuerpo"]["kind"] not in ("expense", "income") or len(m["cuerpo"].get("splits", [])) != 1 \
                or "deferral" in m["cuerpo"] or m["cuerpo"].get("account_id") not in self.soles:
            return
        cuerpo = {**m["cuerpo"], "amount": str(monto), "splits": [{**m["cuerpo"]["splits"][0], "amount": str(monto)}],
                  "pending": m["por_confirmar"]}
        self.ok(self.c.put(f"/moves/{mid}", json=cuerpo), f"editar {mid}")
        signo = -1 if cuerpo["kind"] == "expense" else 1
        m["cuerpo"], m["efecto"] = cuerpo, self.dinero(cuerpo["account_id"], signo * monto)

    @rule(mid=movs, monto=st.decimals(min_value=Decimal("12"), max_value=Decimal("3000"), places=2),
          meses=st.one_of(st.none(), st.integers(2, 12)), inicio=st.dates(min_value=dt.date(2026, 1, 5), max_value=HOY))
    def editar_lo_repartido(self, mid, monto, meses, inicio):
        """Otro monto, otra fecha y otro reparto, o sin repartir: las partes se rehacen y el libro sigue cuadrando."""
        m = self.vivos.get(mid) if mid is not None else None
        if m is None or not m["cuerpo"].get("deferral"):
            return
        cuerpo = {**m["cuerpo"], "amount": str(monto), "date": inicio.isoformat(), "pending": False,
                  "splits": [{**m["cuerpo"]["splits"][0], "amount": str(monto)}],
                  "deferral": {"method": "months", "months": meses} if meses else None}
        self.ok(self.c.put(f"/moves/{mid}", json=cuerpo), f"editar el reparto de {mid}")
        if not meses:
            del cuerpo["deferral"]               # desde ahora es un gasto como los demás
        m["cuerpo"], m["efecto"] = cuerpo, self.dinero(cuerpo["account_id"], -monto)

    @rule(mid=movs)
    def editar_sin_cambiar_nada(self, mid):
        m = self.vivos.get(mid) if mid is not None else None
        if m is None or m["cuerpo"]["kind"] not in ("expense", "income", "transfer"):
            return
        antes = self.foto()
        m["cuerpo"]["pending"] = m["por_confirmar"]     # tal como está ahora (pudo pasar a por confirmar)
        r = self.c.put(f"/moves/{mid}", json=m["cuerpo"])
        if "installments" in m["cuerpo"]:
            # Las compras en cuotas no se editan (se borran y se registran de nuevo): PPM lo rechaza sin tocar nada
            self.rechazado(r, f"editar {m['cuerpo']}")
        else:
            self.ok(r, f"editar igual {mid}")
        assert self.foto() == antes, f"guardar {m['cuerpo']} sin cambios cambió algo"

    @rule(mid=movs)
    def confirmar_o_dejar_por_confirmar(self, mid):
        m = self.vivos.get(mid) if mid is not None else None
        if m is None or m["cuerpo"]["kind"] not in ("expense", "income") or "deferral" in m["cuerpo"] \
                or m["cuerpo"].get("account_id") not in self.soles:
            return
        nuevo = not m["por_confirmar"]
        self.ok(self.c.post(f"/moves/{mid}/state", json={"pending": nuevo}), f"estado {mid}")
        m["por_confirmar"] = m["cuerpo"]["pending"] = nuevo

    @rule(mid=consumes(movs))
    def borrar(self, mid):
        if mid is None or mid not in self.vivos:
            return
        antes = self.foto()
        r = self.c.delete(f"/moves/{mid}")
        if r.status_code == 204:
            del self.vivos[mid]
            # Una compra en cuotas se lleva sus pagos dirigidos
            for pago in [k for k, m in self.vivos.items() if m["cuerpo"].get("compra") == mid]:
                del self.vivos[pago]
        else:   # PPM puede negarse (por ejemplo, si borrarlo deja una deuda sin sentido), pero sin dejar rastro
            self.rechazado(r, f"borrar {self.vivos[mid]['cuerpo']}")
            assert self.foto() == antes, "un borrado rechazado cambió algo"

    # --- Las reglas que nunca se rompen --------------------------------------------------------------

    @invariant()
    def las_reglas(self):
        """Después de cada paso, una sola lectura de las pantallas y se revisan las cuatro reglas."""
        cuentas, personas = self.foto()
        self.cada_asiento_cuadra()
        self.los_saldos_son_los_del_cuaderno(cuentas, personas)
        self.el_patrimonio_solo_cambia_por_ingresos_y_gastos(cuentas)
        self.las_pantallas_no_se_contradicen(cuentas, personas)
        self.lo_abierto_suma_la_deuda()

    def cada_asiento_cuadra(self):
        with psycopg.connect(owner_url()) as c:
            mal = c.execute("""
                SELECT m.id, sum(l.debit), sum(l.credit), sum(l.balance)
                  FROM account_move m JOIN account_move_line l ON l.move_id = m.id
                 WHERE m.user_id = %s
                 GROUP BY m.id
                HAVING sum(l.debit) <> sum(l.credit) OR sum(l.balance) <> 0""", (self.uid,)).fetchall()
        assert not mal, f"asientos descuadrados: {mal}"

    def los_saldos_son_los_del_cuaderno(self, cuentas: dict, personas: dict):
        esperado = self.esperado()
        filas = {a["id"]: a for a in cuentas["have"] + cuentas["owe"]}
        for acc in (*self.soles, self.dolares):
            b = filas[acc]["balances"]
            monto = sum((Decimal(x["amount"]) for x in b), CERO)
            libros = sum((Decimal(x["book"]) for x in b), CERO)
            assert (monto, libros) == (esperado[("monto", acc)], esperado[("libros", acc)]), \
                f"{filas[acc]['name']}: PPM dice {monto} ({libros} en libros); el cuaderno, " \
                f"{esperado[('monto', acc)]} ({esperado[('libros', acc)]})"
        tarjeta = -sum((Decimal(x["amount"]) for x in filas[self.tarjeta]["balances"]), CERO)
        assert tarjeta == esperado[("tarjeta",)], f"la tarjeta: PPM dice que debes {tarjeta}; el cuaderno, {esperado[('tarjeta',)]}"

        gente = {p["id"]: p for p in personas["people"]}
        for p in self.personas:
            for lado, clave in (("owes_me", "cobrar"), ("i_owe", "pagar"), ("keep", "guardo")):
                hay = sum((Decimal(x["amount"]) for x in gente[p][lado]), CERO)
                assert hay == esperado[(clave, p)], f"{gente[p]['name']}, {lado}: PPM dice {hay}; el cuaderno, {esperado[(clave, p)]}"
            assert Decimal(gente[p]["net"]) == esperado[("cobrar", p)] - esperado[("pagar", p)]

    def el_patrimonio_solo_cambia_por_ingresos_y_gastos(self, cuentas: dict):
        libros = lambda filas: sum((Decimal(x["book"]) for a in filas for x in a["balances"]), CERO)  # noqa: E731
        tengo = libros(cuentas["have"]) + libros(cuentas["owe"]) - libros(cuentas["custody"])
        gastos = Decimal(self.c.get("/reports/expenses", params={"period": "2026"}).json()["total"])
        ingresos = Decimal(self.c.get("/reports/income", params={"period": "2026"}).json()["total"])
        assert tengo == self.patrimonio_inicial + ingresos - gastos, \
            f"tienes {tengo} en libros, pero {self.patrimonio_inicial} + {ingresos} de ingresos − {gastos} de gastos " \
            f"= {self.patrimonio_inicial + ingresos - gastos}"

    def las_pantallas_no_se_contradicen(self, cuentas: dict, personas: dict):
        por_tipo: dict[str, Decimal] = defaultdict(Decimal)
        for a in cuentas["have"] + cuentas["owe"]:
            por_tipo[a["kind"]] += Decimal(a["base_total"])
        assert Decimal(personas["owes_me_total"]) == por_tipo["receivable"], "Personas y Cuentas no dicen lo mismo de Por cobrar"
        assert Decimal(personas["i_owe_total"]) == -por_tipo["payable"], "Personas y Cuentas no dicen lo mismo de Por pagar"
        assert Decimal(personas["keep_total"]) == Decimal(cuentas["custody_total"]), "Personas y Cuentas no dicen lo mismo de lo que guardas"
        reporte = self.c.get("/reports/people").json()
        for campo, total in (("owes_me", "owes_me_total"), ("i_owe", "i_owe_total"), ("keep", "keep_total")):
            assert Decimal(reporte[campo]) == Decimal(personas[total]), f"el reporte de Personas no coincide en {campo}"
        for acc in (*self.soles, self.dolares, self.tarjeta):
            ficha = self.c.get(f"/accounts/{acc}").json()
            fila = next(a for a in cuentas["have"] + cuentas["owe"] if a["id"] == acc)
            assert ficha["account"]["balances"] == fila["balances"], f"la ficha de {fila['name']} no dice lo mismo que la lista"

    def lo_abierto_suma_la_deuda(self):
        """En la ficha de cada persona, lo que falta de cada deuda suma lo que debe, y como mucho una
        deuda queda pagada a medias (el cuaderno de fiados: «pagó 60, faltan 40»).

        No se exige que la de a medias sea la más antigua, ni que haya una sola si después de un pago se
        registró una deuda con fecha anterior (al pago, o a la que ya estaba a medias): ese pago no se vuelve a repartir y el siguiente va a la
        antigua, así que quedan dos a medias (lo encontró esta prueba el 13-dic; queda anotado en
        docs/modelo-contable.md para decidirlo al ordenar el backend)."""
        esperado = self.esperado()
        for p in self.personas:
            ficha = self.c.get(f"/partners/{p}").json()
            for lado, clave in (("owes_me", "cobrar"), ("i_owe", "pagar")):
                if esperado[(clave, p)] < 0:     # se borró la deuda y quedó el pago: no hay deuda abierta
                    continue
                items = ficha[lado]
                abierto = sum((Decimal(i["open"]) for i in items), CERO)
                assert abierto == esperado[(clave, p)], \
                    f"{ficha['partner']['name']}, {lado}: lo abierto suma {abierto} y debería ser {esperado[(clave, p)]}"
                a_medias = [i for i in items if CERO < Decimal(i["open"]) < Decimal(i["amount"])]
                assert len(a_medias) <= 1 or (clave, p) in self.desordenado, \
                    f"{ficha['partner']['name']}: más de una deuda pagada a medias"

    def teardown(self) -> None:
        """Se borra todo en orden inverso: cada cuenta vuelve a su saldo de partida y nadie debe nada."""
        try:
            for mid in sorted(self.vivos, key=lambda k: -self.vivos[k]["orden"]):
                self.ok(self.c.delete(f"/moves/{mid}"), f"borrar al final {self.vivos[mid]['cuerpo']}")
            self.vivos.clear()
            assert self.foto() == self.foto_inicial, "después de borrar todo, la plata no volvió a como empezó"
        finally:
            self.c.close()


def test_las_reglas_del_libro_se_cumplen_en_cualquier_historia(reloj):
    run_state_machine_as_test(Libro, settings=settings(
        max_examples=200 if LARGO else 25, stateful_step_count=30 if LARGO else 15, deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much]))


def test_historia_fija_borrar_la_deuda_mas_antigua_ya_cobrada(reloj):
    """Una historia escrita a mano, porque el azar casi nunca la arma: tres préstamos, un cobro que paga
    el primero y la mitad del segundo, y se borra el primero. El cobro se vuelve a repartir: paga el
    segundo y la mitad del tercero. Después, pagarle a quien pagó por ti y devolver lo que guardas."""
    libro = Libro()
    try:
        ana = 0
        prestamos = [libro.prestar(ana, 1, Decimal("100.00"), f"2026-0{m}-10") for m in (2, 3, 4)]
        libro.las_reglas()
        libro.cobrar_lo_que_debe(ana, 0, 0.5, "2026-05-10")      # cobra 150 de 300
        libro.las_reglas()
        libro.borrar(prestamos[0])
        libro.las_reglas()
        libro.pagarle_lo_que_debo(1, 0, 0.5, "2026-05-20")
        libro.devolverle_su_plata(2, 0, 0.5, "2026-05-21")
        libro.las_reglas()
    finally:
        libro.teardown()


@pytest.mark.parametrize("modo", ["next", "fewer", "smaller"])
def test_historia_fija_dos_pagos_dirigidos_con_interes(reloj, modo):
    """El azar pocas veces encadena dos: una compra con interés, dos pagos dirigidos, se deshace el
    primero y después se borra la compra, que se lleva el segundo."""
    libro = Libro()
    try:
        compra = libro.compra_con_tarjeta(Decimal("1000.00"), 12, "2026-05-10", Decimal("7.35"))
        libro.las_reglas()
        primero = libro.pago_dirigido_a_las_cuotas(compra, 1, 30, 60, modo)
        libro.las_reglas()
        segundo = libro.pago_dirigido_a_las_cuotas(compra, 0, 20, 100, modo)
        libro.las_reglas()
        assert primero in libro.vivos and segundo in libro.vivos
        libro.borrar(primero)
        libro.las_reglas()
        libro.borrar(compra)
        libro.las_reglas()
        assert segundo not in libro.vivos
    finally:
        libro.teardown()


def test_historia_fija_un_prestamo_mas_antiguo_que_el_que_ya_se_empezo_a_pagar(reloj):
    """Lo encontró el azar el 31-dic: el cobro lleva una fecha anterior al préstamo que paga, y después
    llega otro préstamo de ese mismo día. El siguiente cobro va al más antiguo y quedan dos a medias."""
    libro = Libro()
    try:
        libro.prestar(1, 0, Decimal("3.34"), "2026-06-15")
        libro.cobrar_lo_que_debe(1, 1, 0.8747654862783111, "2026-01-05")
        libro.las_reglas()
        libro.prestar(1, 1, Decimal("225.40"), "2026-01-05")
        libro.las_reglas()
        libro.cobrar_lo_que_debe(1, 1, 0.671753620921835, "2026-01-05")
        libro.las_reglas()
    finally:
        libro.teardown()
