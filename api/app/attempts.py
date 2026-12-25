"""Límite de intentos: el portero que, tras varias llaves equivocadas, te hace esperar.

Cada intento se cuenta en la base antes de hacerlo y en su propia transacción: si después falla, la
cuenta queda. Con un tope de 0 no hay límite (así corren el desarrollo y las pruebas al crear cuentas).
"""

import ipaddress
from datetime import timedelta

from app.config import get_settings
from app.db import anon_transaction, scalar
from app.errors import PPMError
from app.security import token_hash


class TooManyAttempts(PPMError):
    def __init__(self, message: str) -> None:
        super().__init__(429, message)


def network(address: str | None) -> str:
    """La conexión de la que viene un pedido. En IPv6 cada casa recibe un bloque /64 entero y puede
    cambiar de dirección cuando quiera: se cuenta el bloque, no la dirección."""
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return address or ""
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def _wait(seconds: int) -> str:
    minutes = (seconds + 59) // 60
    return "1 minuto" if minutes == 1 else f"{minutes} minutos"


def _take(key: str, most: int, window: timedelta) -> int:
    if most <= 0:
        return 0
    with anon_transaction() as conn:
        return scalar(conn, "SELECT auth_attempt_take(%s, %s, %s)", (key, most, window))


def _login_key(email: str, address: str | None) -> str:
    return token_hash(f"login|{email.strip().lower()}|{network(address)}")


def take_login(email: str, address: str | None) -> None:
    """Correo y conexión juntos: quien falla desde otro lado no bloquea a la dueña de la cuenta."""
    s = get_settings()
    if left := _take(_login_key(email, address), s.login_max_attempts, timedelta(minutes=s.login_wait_minutes)):
        raise TooManyAttempts(f"Demasiados intentos. Espera {_wait(left)} y vuelve a probar.")


def clear_login(email: str, address: str | None) -> None:
    with anon_transaction() as conn:
        conn.execute("SELECT auth_attempt_clear(%s)", (_login_key(email, address),))


def take_reset(email: str) -> None:
    """Se cuenta igual tenga o no cuenta ese correo: el aviso no lo delata."""
    key = token_hash(f"reset|{email.strip().lower()}")
    if left := _take(key, get_settings().reset_max_per_hour, timedelta(hours=1)):
        raise TooManyAttempts("Ya pediste varios enlaces para ese correo. Revisa también el correo no deseado, "
                              f"o espera {_wait(left)} para pedir otro.")


def take_signup(address: str | None) -> None:
    key = token_hash(f"signup|{network(address)}")
    if left := _take(key, get_settings().signup_max_per_hour, timedelta(hours=1)):
        raise TooManyAttempts("Demasiados intentos de crear una cuenta desde tu conexión. "
                              f"Espera {_wait(left)} y vuelve a probar.")
