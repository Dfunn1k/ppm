"""Las reglas de los cálculos puros, con miles de casos inventados (Hypothesis).

Analogía: en vez de revisar una suma con tres ejemplos que uno elige, se le dan miles de números al
azar y se pregunta lo que siempre tiene que cumplirse: que las partes sumen el total, que ninguna sea
cero ni negativa, que las fechas avancen. Si un caso lo rompe, Hypothesis lo achica hasta el ejemplo
más simple que falla y lo muestra.

No tocan la base: son las funciones que reparten montos y cuentan meses.
"""

import calendar
import datetime as dt
import itertools
from decimal import ROUND_HALF_UP, Decimal

from hypothesis import example, given, settings
from hypothesis import strategies as st

from app import budget, moves, reports
from app.accounts import AccountError
from app.moves import DeferralInput, MoveInput

CENT = Decimal("0.01")
settings.register_profile("ppm", max_examples=300, deadline=None)
settings.load_profile("ppm")

# Montos como los escribe la persona: de un céntimo a un millón, con dos decimales
montos = st.decimals(min_value=CENT, max_value=Decimal("1000000"), places=2)
fechas = st.dates(min_value=dt.date(2020, 1, 1), max_value=dt.date(2035, 12, 31))


# --- Repartir en el tiempo (diferidos) -----------------------------------------------------------

@given(total=montos, n=st.integers(2, 60), start=fechas)
@example(total=Decimal("100.00"), n=3, start=dt.date(2026, 1, 31))     # 33.33 + 33.33 + 33.34, y fin de mes
@example(total=Decimal("0.60"), n=60, start=dt.date(2026, 2, 28))      # un céntimo por mes
def test_por_meses_las_partes_suman_el_total(total, n, start):
    try:
        partes = moves.deferral_schedule(total, DeferralInput("months", months=n), start)
    except AccountError as e:
        # Solo se rechaza si las partes iguales (redondeadas) ya se comen el total y la última quedaría
        # en cero o negativa: 0.23 en 9 meses son 0.03 × 8 = 0.24
        parte = (total / n).quantize(CENT, rounding=ROUND_HALF_UP)
        assert e.status == 400 and (parte <= 0 or parte * (n - 1) >= total)
        return
    assert sum(a for _, _, a in partes) == total
    assert len(partes) == n
    assert all(a > 0 and a == a.quantize(CENT) for _, _, a in partes)
    # Iguales, salvo la última, que cierra el redondeo (como mucho medio céntimo por parte)
    assert len({a for _, _, a in partes[:-1]}) == 1
    assert abs(partes[-1][2] - partes[0][2]) <= CENT * n / 2
    # Una por mes, el mismo día (o el último del mes, si es más corto)
    for k, (d, dias, _) in enumerate(partes):
        assert dias is None
        y, m = divmod(start.month - 1 + k, 12)
        assert (d.year, d.month) == (start.year + y, m + 1)
        assert d.day == min(start.day, calendar.monthrange(d.year, d.month)[1])


@given(total=montos, start=fechas, largo=st.integers(1, 1829))
@example(total=Decimal("1200.00"), start=dt.date(2026, 1, 15), largo=364)
@example(total=Decimal("31.00"), start=dt.date(2024, 2, 29), largo=30)   # año bisiesto
@example(total=Decimal("15.98"), start=dt.date(2020, 1, 1), largo=1127)  # 38 tramos: el último quedaría negativo y se rechaza
def test_por_dias_las_partes_suman_el_total_y_cubren_cada_dia(total, start, largo):
    end = start + dt.timedelta(days=largo)
    try:
        partes = moves.deferral_schedule(total, DeferralInput("days", end=end), start)
    except AccountError as e:
        # Se rechaza si cabe en un solo mes, o si alguna parte queda en cero o menos: un tramo
        # redondeado a cero o la última, que carga con el redondeo de todas las anteriores (con muchos
        # tramos y poca plata, 15.98 en 38 tramos, ese redondeo se come al último tramo corto)
        assert e.status == 400
        dias = list(_dias_por_mes(start, end))
        redondeadas = [(total * n / (largo + 1)).quantize(CENT, rounding=ROUND_HALF_UP) for n in dias[:-1]]
        assert len(dias) < 2 or any(a <= 0 for a in redondeadas) or total - sum(redondeadas) <= 0
        return
    assert sum(a for _, _, a in partes) == total
    assert all(a > 0 for _, _, a in partes)
    assert all(dias is not None for _, dias, _ in partes)        # por días, cada parte dice cuántos cubre
    assert sum(dias or 0 for _, dias, _ in partes) == largo + 1        # ningún día se pierde ni se repite
    assert partes[0][0] == start
    for (d1, n1, _), (d2, _, _) in itertools.pairwise(partes):
        assert d1 + dt.timedelta(days=n1 or 0) == d2                   # cada tramo empieza donde terminó el otro
        assert d2.day == 1                                        # y los siguientes, el primero de su mes
    for d, n, _ in partes:
        assert n is not None
        fin = d + dt.timedelta(days=n - 1)
        assert (fin.year, fin.month) == (d.year, d.month)         # un tramo no cruza de mes
    # Cada tramo es proporcional a sus días: no se aleja más de un céntimo, salvo el último que cierra
    span = largo + 1
    for _, n, a in partes[:-1]:
        assert abs(a - total * n / span) <= CENT


def _dias_por_mes(start, end):
    d = start
    while d <= end:
        fin = min(dt.date(d.year, d.month, calendar.monthrange(d.year, d.month)[1]), end)
        yield (fin - d).days + 1
        d = fin + dt.timedelta(days=1)


def test_un_reparto_de_un_solo_mes_se_rechaza():
    try:
        moves.deferral_schedule(Decimal("100"), DeferralInput("days", end=dt.date(2026, 1, 30)), dt.date(2026, 1, 2))
    except AccountError as e:
        assert "más de un mes" in str(e)
    else:
        raise AssertionError("tenía que rechazarse")


# --- Cuotas -----------------------------------------------------------------------------------------

@given(total=montos, n=st.integers(1, 60))
@example(total=Decimal("1499.00"), n=6)
@example(total=Decimal("100.00"), n=3)
@example(total=Decimal("0.50"), n=11)        # diez de 0.05 y la última en cero: se rechaza
def test_las_cuotas_sin_interes_suman_el_precio(total, n):
    m = MoveInput("expense", 1, total, installments=n)
    try:
        partes = moves._parts(m, moves._installment_total(m))
    except AccountError as e:
        # Solo si las cuotas iguales (redondeadas) ya se comen el precio y la última quedaría en cero o menos
        cuota = (total / n).quantize(CENT, rounding=ROUND_HALF_UP)
        assert e.status == 400 and (cuota <= 0 or cuota * (n - 1) >= total)
        return
    assert all(p > 0 for p in partes)
    assert sum(partes) == total
    assert len(partes) == n
    assert len(set(partes[:-1])) <= 1                             # iguales, salvo la última
    assert abs(partes[-1] - partes[0]) <= CENT * n / 2


@given(cuota=montos, n=st.integers(1, 60), precio=montos)
def test_con_cronograma_cada_cuota_es_la_del_banco(cuota, n, precio):
    m = MoveInput("expense", 1, precio, installments=n, installment_amount=cuota)
    try:
        total = moves._installment_total(m)
    except AccountError:
        assert cuota * n < precio                                  # solo si no llega a lo que costó
        return
    assert total == cuota * n >= precio
    assert moves._parts(m, total) == [cuota] * n


# --- Meses: las tres formas de sumar meses están de acuerdo -----------------------------------------

@given(d=fechas, k=st.integers(-120, 120))
@example(d=dt.date(2026, 1, 31), k=1)
@example(d=dt.date(2024, 2, 29), k=12)
@example(d=dt.date(2026, 3, 31), k=-1)
def test_sumar_meses(d, k):
    primero = d.replace(day=1)
    a, b, c = moves._add_months(d, k), budget.add_months(primero, k), reports._add_months(primero, k)
    assert b == c == a.replace(day=1)                              # el mismo mes en las tres
    assert a.day == min(d.day, calendar.monthrange(a.year, a.month)[1])
    assert budget.add_months(budget.add_months(primero, k), -k) == primero   # ida y vuelta, en meses enteros
    assert budget.month_end(b) + dt.timedelta(days=1) == budget.add_months(b, 1)


# --- La edad del dinero ------------------------------------------------------------------------------

flujos = st.lists(st.tuples(st.dates(min_value=dt.date(2026, 1, 1), max_value=dt.date(2026, 12, 31)),
                            st.decimals(min_value=Decimal("-5000"), max_value=Decimal("5000"), places=2)),
                  max_size=40).map(lambda f: sorted(f, key=lambda x: x[0]))


@given(flujos=flujos, hoy=st.dates(min_value=dt.date(2026, 1, 1), max_value=dt.date(2026, 12, 31)))
@settings(max_examples=500)
def test_la_edad_del_dinero_no_es_negativa_ni_mayor_que_lo_que_hubo(flujos, hoy):
    edad = budget.age_of_money(flujos, hoy)
    gastos = [d for d, a in flujos if a < 0 and d <= hoy]
    assert edad.outflows == min(len(gastos), budget.AGE_OUTFLOWS)
    if not gastos:
        assert edad.days is None
        return
    entradas = [d for d, a in flujos if a > 0 and d <= hoy]
    tope = (max(gastos) - min(entradas)).days if entradas else 0
    assert edad.days is not None and 0 <= edad.days <= max(tope, 0)


@given(monto=st.decimals(min_value=CENT, max_value=Decimal("5000"), places=2),
       dias=st.integers(0, 300))
def test_lo_que_entra_y_sale_entero_tiene_la_edad_de_la_espera(monto, dias):
    entra = dt.date(2026, 1, 1)
    sale = entra + dt.timedelta(days=dias)
    assert budget.age_of_money([(entra, monto), (sale, -monto)], sale).days == dias


@given(monto=st.decimals(min_value=CENT, max_value=Decimal("5000"), places=2))
def test_lo_gastado_sin_plata_tiene_edad_cero(monto):
    hoy = dt.date(2026, 6, 1)
    assert budget.age_of_money([(hoy, -monto)], hoy).days == 0


# --- Montos como los lee la persona ------------------------------------------------------------------

@given(monto=st.decimals(min_value=Decimal("-99999999.99"), max_value=Decimal("99999999.99"), places=2),
       moneda=st.sampled_from(["PEN", "USD", "EUR", "CLP"]))
def test_un_monto_escrito_se_puede_leer_de_vuelta(monto, moneda):
    texto = moves.fmt(moneda, monto)
    simbolo, cifra = texto.split(" ", 1)
    assert simbolo == moves.SYMBOLS.get(moneda, moneda)
    assert Decimal(cifra.replace(",", "")) == monto
    assert cifra.split(".")[-1].isdigit() and len(cifra.split(".")[-1]) == 2
