"""Lógica de acceso: crear cuenta, iniciar y cerrar sesión, contraseñas.

No sabe nada de HTTP: recibe datos simples y devuelve dataclasses o lanza errores propios.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg

from app import attempts, filestore, google
from app.config import get_settings
from app.db import anon_transaction, one, one_as, row_as, scalar, user_transaction
from app.errors import PPMError
from app.mail import Mail, Mailer
from app.security import hash_password, new_token, token_hash, verify_password


class EmailTaken(PPMError):
    def __init__(self) -> None:
        super().__init__(409, "Ese correo ya tiene una cuenta")


class BadCredentials(PPMError):
    """Una contraseña que no es; al entrar no decimos si falló el correo o la contraseña."""


@dataclass(frozen=True)
class NewSession:
    user_id: int
    token: str          # va a la cookie; la base solo guarda su huella


def _open_session(conn: psycopg.Connection, user_id: int, user_agent: str | None) -> NewSession:
    token, digest = new_token()
    expires = datetime.now(UTC) + timedelta(days=get_settings().session_days)
    conn.execute("SELECT auth_session_create(%s, %s, %s, %s)", (user_id, digest, expires, user_agent))
    return NewSession(user_id, token)


def signup(name: str, email: str, password: str, user_agent: str | None = None,
           address: str | None = None) -> NewSession:
    attempts.take_signup(address)
    with anon_transaction() as conn:
        try:
            with conn.transaction():
                user_id = scalar(conn, "SELECT auth_signup(%s, %s, %s)",
                                       (name, email, hash_password(password)))
        except psycopg.errors.UniqueViolation:
            raise EmailTaken from None
        return _open_session(conn, user_id, user_agent)


def login(email: str, password: str, user_agent: str | None = None, address: str | None = None) -> NewSession:
    attempts.take_login(email, address)   # antes de mirar la contraseña, exista o no la cuenta
    with anon_transaction() as conn:
        row = conn.execute("SELECT user_id, password_hash FROM auth_login_lookup(%s)", (email,)).fetchone()
        user_id, password_hash = row if row else (None, None)
        if not verify_password(password_hash, password) or user_id is None:   # tarda lo mismo si el correo no existe
            raise BadCredentials(401, "Correo o contraseña incorrectos")
        session = _open_session(conn, user_id, user_agent)
    attempts.clear_login(email, address)
    return session


def session_user(token: str) -> int | None:
    """¿De quién es esta cookie? None si no existe o venció."""
    with anon_transaction() as conn:
        return scalar(conn, "SELECT auth_session_user(%s)", (token_hash(token),))


def logout(token: str) -> None:
    with anon_transaction() as conn:
        conn.execute("SELECT auth_session_delete(%s)", (token_hash(token),))


def logout_everywhere(user_id: int) -> int:
    with user_transaction(user_id) as conn:
        return scalar(conn, "SELECT auth_session_delete_all()")


def change_password(user_id: int, current_token: str, current: str | None, new: str) -> None:
    """Pide la contraseña actual; cierra las demás sesiones y deja viva esta. Quien entró con
    Google y todavía no tiene contraseña la crea sin «actual»."""
    with user_transaction(user_id) as conn:
        stored = scalar(conn, "SELECT password FROM res_users")
        if stored is not None and not verify_password(stored, current or ""):
            raise BadCredentials(400, "La contraseña actual no es correcta")
        conn.execute("SELECT auth_password_set(%s, %s)", (hash_password(new), token_hash(current_token)))


def request_password_reset(email: str) -> Mail | None:
    """Prepara el correo con el enlace, o None si el correo no tiene cuenta."""
    attempts.take_reset(email)
    s = get_settings()
    token, digest = new_token()
    expires = datetime.now(UTC) + timedelta(minutes=s.reset_minutes)
    with anon_transaction() as conn:
        exists = scalar(conn, "SELECT auth_reset_request(%s, %s, %s)", (email, digest, expires))
    if not exists:
        return None
    link = f"{s.app_url}/restablecer?token={token}"
    return Mail(
        to=email,
        subject="Recupera tu contraseña de PPM",
        body=(
            "Hola:\n\n"
            "Alguien pidió cambiar la contraseña de tu cuenta de PPM. Si fuiste tú, abre este enlace:\n\n"
            f"{link}\n\n"
            f"El enlace sirve una sola vez y vence en {s.reset_minutes} minutos. "
            "Si no lo pediste, ignora este correo: tu contraseña sigue igual.\n"
        ),
    )


def confirm_password_reset(token: str, new: str) -> bool:
    """Pone la contraseña nueva y cierra todas las sesiones. False si el enlace venció o ya se usó."""
    with anon_transaction() as conn:
        return scalar(conn, "SELECT auth_reset_confirm(%s, %s)",
                            (token_hash(token), hash_password(new)))


def send_quietly(mailer: Mailer, mail: Mail) -> None:
    """Se llama después de responder: si el correo falla, queda en el registro."""
    try:
        mailer.send(mail)
    except Exception:
        # Sin la dirección: el registro no guarda datos de la persona; el código del pedido basta para ubicarlo
        logging.getLogger("ppm.mail").exception("No se pudo enviar el correo «%s»", mail.subject)


# ── Entrar con Google ────────────────────────────────────────────────────────────────────────

PENDING_MINUTES = 15


class GoogleInUse(PPMError):
    def __init__(self) -> None:
        super().__init__(409, "Esa cuenta de Google ya entra a otra cuenta de PPM")


class GoogleLinkedOther(Exception):
    """El correo tiene cuenta, pero unida a otra cuenta de Google."""


class PendingExpired(PPMError):
    """La unión pendiente venció o ya se usó."""

    def __init__(self) -> None:
        super().__init__(410, "Pasaron más de 15 minutos. Vuelve a entrar con Google.")


class NoOtherKey(PPMError):
    """Sin contraseña, desvincular Google la dejaría sin forma de entrar."""

    def __init__(self) -> None:
        super().__init__(409, "Primero crea una contraseña: sin ella no tendrías cómo entrar")


@dataclass(frozen=True)
class GoogleResult:
    session: NewSession | None = None   # entró (o se creó la cuenta)
    pending: str | None = None          # el correo ya tiene cuenta: este número espera su contraseña


def google_login(who: google.Identity, user_agent: str | None = None) -> GoogleResult:
    with anon_transaction() as conn:
        user_id, outcome = one(conn, "SELECT * FROM auth_oauth_lookup(%s, %s, %s)",
                                        (google.PROVIDER, who.sub, who.email))
        if outcome == "login":
            return GoogleResult(session=_open_session(conn, user_id, user_agent))
        if outcome == "linked_other":
            raise GoogleLinkedOther
        if outcome == "existing":
            token, digest = new_token()
            expires = datetime.now(UTC) + timedelta(minutes=PENDING_MINUTES)
            conn.execute("SELECT auth_oauth_pending_create(%s, %s, %s, %s, %s, %s)",
                         (user_id, digest, expires, google.PROVIDER, who.sub, who.email))
            return GoogleResult(pending=token)
        try:
            with conn.transaction():
                user_id = scalar(conn, "SELECT auth_oauth_signup(%s, %s, %s, %s)",
                                       (who.name, google.PROVIDER, who.sub, who.email))
        except psycopg.errors.UniqueViolation:   # alguien con ese correo o esa Google justo ahora
            raise GoogleInUse from None
        return GoogleResult(session=_open_session(conn, user_id, user_agent))


@dataclass(frozen=True)
class Pending:
    email: str          # la cuenta de PPM
    google_email: str   # la cuenta de Google que espera unirse


def google_pending(token: str) -> Pending | None:
    with anon_transaction() as conn:
        return row_as(conn, Pending, "SELECT login AS email, oauth_email AS google_email FROM auth_oauth_pending(%s)",
                      (token_hash(token),))


def google_pending_confirm(token: str, password: str, user_agent: str | None = None,
                           address: str | None = None) -> NewSession:
    """Une la cuenta de Google pendiente con la contraseña de la cuenta de PPM, y entra."""
    pending = google_pending(token)
    if pending is None:
        raise PendingExpired
    attempts.take_login(pending.email, address)   # es la misma contraseña que en Entrar: la misma cuenta de fallos
    with anon_transaction() as conn:
        row = conn.execute("SELECT user_id, password_hash FROM auth_oauth_pending(%s)", (token_hash(token),)).fetchone()
        if row is None:
            raise PendingExpired
        _, password_hash = row
        if not verify_password(password_hash, password):
            raise BadCredentials(401, "No es la contraseña de esa cuenta")
        try:
            with conn.transaction():
                user_id = scalar(conn, "SELECT auth_oauth_pending_confirm(%s)", (token_hash(token),))
        except psycopg.errors.UniqueViolation:
            raise GoogleInUse from None
        if user_id is None:
            raise PendingExpired
        session = _open_session(conn, user_id, user_agent)
    attempts.clear_login(pending.email, address)
    return session


def google_link(user_id: int, who: google.Identity) -> None:
    with user_transaction(user_id) as conn:
        try:
            with conn.transaction():
                conn.execute("SELECT auth_oauth_link(%s, %s, %s)", (google.PROVIDER, who.sub, who.email))
        except psycopg.errors.UniqueViolation:
            raise GoogleInUse from None


def google_unlink(user_id: int) -> None:
    with user_transaction(user_id) as conn:
        try:
            with conn.transaction():
                conn.execute("SELECT auth_oauth_unlink()")
        except psycopg.errors.CheckViolation:
            raise NoOtherKey from None


# ── Eliminar mi cuenta ──────────────────────────────────────────────────────────────────────────

class WrongConfirmation(PPMError):
    """No es su contraseña (o, sin contraseña, no es su correo)."""


@dataclass(frozen=True)
class Deletion:
    """Lo que se va al eliminar la cuenta, para verlo antes de firmar."""
    accounts: int        # las tuyas, como en Cuentas: sin categorías ni las de la app (Por cobrar…)
    moves: int
    attachments: int
    recurring: int


def deletion_preview(user_id: int) -> Deletion:
    with user_transaction(user_id) as conn:
        return one_as(conn, Deletion, """
            SELECT (SELECT count(*) FROM account_account WHERE active AND account_type IN ('asset', 'liability')
                                                           AND system_role IS NULL) AS accounts,
                   (SELECT count(*) FROM account_move) AS moves,
                   (SELECT count(*) FROM ir_attachment) AS attachments,
                   (SELECT count(*) FROM account_recurring) AS recurring""")


def delete_account(user_id: int, password: str | None, email: str | None) -> None:
    """Borra la cuenta y todo lo suyo, al instante. Con contraseña se confirma con ella; quien
    entró solo con Google, escribiendo su correo. Después, sus archivos del disco."""
    with user_transaction(user_id) as conn:
        stored, login = one(conn, "SELECT password, login FROM res_users")
        ok = (verify_password(stored, password or "") if stored is not None
              else (email or "").strip().lower() == login.lower())
        if not ok:
            raise WrongConfirmation(400, "No es tu contraseña" if password is not None else "No es tu correo")
        conn.execute("SELECT auth_account_delete()")
    filestore.remove_all(user_id)
    logging.getLogger("ppm.auth").info("Cuenta %s eliminada", user_id)
