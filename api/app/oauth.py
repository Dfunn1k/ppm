"""El portero de PPM para apps como Claude (OAuth 2.1, boceto Caso35).

Analogía: una app conectada lleva una tarjeta de acceso. PPM la entrega solo si tú tocas «Permitir»
en tu sesión; la tarjeta abre la sala (ver) y el buzón (anotar por confirmar), y la cancelas en
Mi cuenta › Apps conectadas. Nunca ve tu contraseña.

El recorrido, como lo pide MCP:
1. La app se registra sola (`register`, RFC 7591) y recibe su `client_id`.
2. Te manda a `/oauth/authorize`; PPM revisa el pedido (`check`) y te muestra «¿Dejas que … entre?».
3. Al permitir (`approve`) vuelve a la app con un código de un solo uso, atado a PKCE (S256).
4. La app canjea el código por una llave de acceso (1 hora) y otra para renovar (`exchange`), y la
   de renovar se cambia por otra cada vez que se usa (`refresh`). Sin uso en 30 días, se cae sola.

No sabe nada de HTTP: recibe datos simples y devuelve dataclasses o lanza OAuthError.
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

from app.config import get_settings
from app.db import anon_transaction, user_transaction
from app.security import new_token, token_hash

SCOPE = "ppm"
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)      # «30 días sin uso»: cada renovación trae una nueva
CODE_TTL = timedelta(minutes=5)


class OAuthError(Exception):
    """Un error con su código de OAuth (invalid_request, invalid_grant…) y una explicación."""

    def __init__(self, error: str, description: str, status: int = 400, back: "Request | None" = None) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status
        self.back = back       # en /authorize: el pedido, para avisarle a la app en su dirección de vuelta


class BadClient(Exception):
    """La app o su dirección de vuelta no son válidas: no se puede volver a ella para avisar."""


# --- Direcciones ------------------------------------------------------------------------------

def issuer() -> str:
    """El portero es el dominio de PPM (https://ppm.ejemplo.com)."""
    return get_settings().app_url


def api_url() -> str:
    return f"{get_settings().app_url}/api"


def resource_url() -> str:
    """El conector: lo que se pega en Claude."""
    return f"{api_url()}/mcp"


def authorization_metadata() -> dict:
    """RFC 8414: dónde está cada puerta del portero."""
    api = api_url()
    return {
        "issuer": issuer(),
        "authorization_endpoint": f"{api}/oauth/authorize",
        "token_endpoint": f"{api}/oauth/token",
        "registration_endpoint": f"{api}/oauth/register",
        "revocation_endpoint": f"{api}/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "revocation_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "scopes_supported": [SCOPE],
    }


def resource_metadata() -> dict:
    """RFC 9728: el conector dice quién es su portero."""
    return {
        "resource": resource_url(),
        "resource_name": "PPM",
        "authorization_servers": [issuer()],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
    }


def resource_metadata_url() -> str:
    return f"{issuer()}/.well-known/oauth-protected-resource/api/mcp"


# --- 1. Registro de la app --------------------------------------------------------------------

@dataclass(frozen=True)
class Registered:
    client_id: str
    client_secret: str | None
    name: str
    redirect_uris: list[str]
    auth_method: str


def _valid_redirect(uri: str) -> bool:
    """https, o http solo en este mismo equipo (apps de escritorio). Sin fragmento."""
    try:
        u = urlsplit(uri)
    except ValueError:
        return False
    if u.fragment or not u.netloc or len(uri) > 500:
        return False
    if u.scheme == "https":
        return True
    return u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")


def register(name: str | None, redirect_uris: list[str], auth_method: str | None) -> Registered:
    if not redirect_uris or len(redirect_uris) > 10 or not all(_valid_redirect(u) for u in redirect_uris):
        raise OAuthError("invalid_redirect_uri", "Las direcciones de vuelta deben ser https")
    method = auth_method or "client_secret_basic"
    if method not in ("none", "client_secret_post", "client_secret_basic"):
        raise OAuthError("invalid_client_metadata", "Ese método para identificar la app no está disponible")
    label = (name or "").strip()[:80] or urlsplit(redirect_uris[0]).hostname or "Una app"
    client_id = secrets.token_urlsafe(24)
    secret, digest = (None, None) if method == "none" else new_token()
    with anon_transaction() as conn:
        conn.execute("SELECT oauth_client_register(%s, %s, %s, %s)", (client_id, digest, label, redirect_uris))
    return Registered(client_id, secret, label, redirect_uris, method)


@dataclass(frozen=True)
class Client:
    id: int
    name: str
    redirect_uris: list[str]
    secret_hash: str | None


def _client(client_id: str | None) -> Client | None:
    if not client_id or len(client_id) > 200:
        return None
    with anon_transaction() as conn:
        row = conn.execute("SELECT id, name, redirect_uris, secret_hash FROM oauth_client_get(%s)",
                           (client_id,)).fetchone()
    return Client(*row) if row else None


def authenticate(client_id: str | None, secret: str | None) -> Client:
    """En /token y /revoke: la app es quien dice ser (con secreto, si se registró con uno)."""
    c = _client(client_id)
    if c is None:
        raise OAuthError("invalid_client", "No conocemos esa app", 401)
    if c.secret_hash is not None and not (secret and hmac.compare_digest(c.secret_hash, token_hash(secret))):
        raise OAuthError("invalid_client", "La app no se identificó bien", 401)
    return c


# --- 2. El pedido de entrar -------------------------------------------------------------------

@dataclass(frozen=True)
class Request:
    """Lo que la app pide en /oauth/authorize, ya revisado."""
    client: Client
    redirect_uri: str
    code_challenge: str
    state: str | None
    resource: str | None

    @property
    def host(self) -> str:
        """Desde dónde lo pidió (claude.ai): se muestra en la pregunta."""
        return urlsplit(self.redirect_uri).hostname or self.redirect_uri


def check(client_id: str | None, redirect_uri: str | None, response_type: str | None,
          code_challenge: str | None, code_challenge_method: str | None, state: str | None,
          resource: str | None) -> Request:
    """Revisa el pedido. Si la app o su vuelta no sirven, BadClient (no se le puede avisar); si falta
    otra cosa, OAuthError, que se devuelve a la app. El scope no cuenta: PPM da siempre el mismo."""
    c = _client(client_id)
    if c is None:
        raise BadClient
    if redirect_uri is None and len(c.redirect_uris) == 1:
        redirect_uri = c.redirect_uris[0]
    if redirect_uri not in c.redirect_uris:
        raise BadClient
    r = Request(c, redirect_uri, code_challenge or "", state, resource)
    if response_type != "code":
        raise OAuthError("unsupported_response_type", "Solo se pide con code", back=r)
    if not code_challenge or code_challenge_method != "S256" or not 43 <= len(code_challenge) <= 128:
        raise OAuthError("invalid_request", "Falta PKCE con S256", back=r)
    if resource and resource.rstrip("/") not in (resource_url(), api_url(), issuer()):
        raise OAuthError("invalid_target", "Ese recurso no es este PPM", back=r)
    return r


def back_to(r: Request, **params: str | None) -> str:
    """La dirección de vuelta a la app, con el código o el error y su state."""
    query = {k: v for k, v in {**params, "state": r.state, "iss": issuer()}.items() if v is not None}
    sep = "&" if "?" in r.redirect_uri else "?"
    return f"{r.redirect_uri}{sep}{urlencode(query)}"


def approve(user_id: int, r: Request) -> str:
    """«Permitir»: le da la tarjeta a la app y devuelve adónde vuelve el navegador, con el código."""
    code, digest = new_token()
    expires = datetime.now(UTC) + CODE_TTL
    with user_transaction(user_id) as conn:
        conn.execute("SELECT oauth_code_create(%s, %s, %s, %s, %s, %s)",
                     (r.client.id, digest, r.redirect_uri, r.code_challenge, r.resource, expires))
    return back_to(r, code=code)


def deny(r: Request) -> str:
    return back_to(r, error="access_denied", error_description="No lo permitiste")


# --- 3. Las llaves ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_in: int


def _issue(conn, grant_id: int) -> Tokens:
    access, access_hash = new_token()
    refresh, refresh_hash = new_token()
    now = datetime.now(UTC)
    conn.execute("SELECT oauth_token_issue(%s, %s, %s, %s, %s)",
                 (grant_id, access_hash, now + ACCESS_TTL, refresh_hash, now + REFRESH_TTL))
    return Tokens(access, refresh, int(ACCESS_TTL.total_seconds()))


def _s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def exchange(client: Client, code: str | None, redirect_uri: str | None, verifier: str | None) -> Tokens:
    """Canjear el código por las llaves. Pide el mismo PKCE y la misma vuelta del pedido."""
    if not code or not verifier:
        raise OAuthError("invalid_request", "Faltan el código o el verificador")
    # El canje queda guardado aunque lo que sigue falle: un código se gasta con el primer intento
    with anon_transaction() as conn:
        row = conn.execute("SELECT grant_id, redirect_uri, code_challenge FROM oauth_code_redeem(%s, %s)",
                           (token_hash(code), client.id)).fetchone()
    if row is None:
        raise OAuthError("invalid_grant", "El código no sirve: venció o ya se usó")
    grant_id, expected_uri, challenge = row
    if redirect_uri is not None and redirect_uri != expected_uri:
        raise OAuthError("invalid_grant", "La dirección de vuelta no es la del pedido")
    if not hmac.compare_digest(_s256(verifier), challenge):
        raise OAuthError("invalid_grant", "El verificador de PKCE no coincide")
    with anon_transaction() as conn:
        return _issue(conn, grant_id)


def refresh(client: Client, refresh_token: str | None) -> Tokens:
    if not refresh_token:
        raise OAuthError("invalid_request", "Falta la llave para renovar")
    with anon_transaction() as conn:
        grant_id = conn.execute("SELECT oauth_refresh_redeem(%s, %s)",
                                (token_hash(refresh_token), client.id)).fetchone()[0]
        if grant_id is None:
            raise OAuthError("invalid_grant", "La llave para renovar no sirve: venció o la desconectaste")
        return _issue(conn, grant_id)


def revoke(client: Client, token: str | None) -> None:
    if token:
        with anon_transaction() as conn:
            conn.execute("SELECT oauth_token_revoke(%s, %s)", (token_hash(token), client.id))


@dataclass(frozen=True)
class Caller:
    """Quién llama al conector: la persona y la app."""
    user_id: int
    client_id: int
    client_name: str


def caller(access_token: str) -> Caller | None:
    """¿De quién es esta llave de acceso? None si no existe, venció o la desconectaste."""
    if not access_token or len(access_token) > 200:
        return None
    with anon_transaction() as conn:
        row = conn.execute("SELECT user_id, client_id, client_name FROM oauth_access_user(%s)",
                           (token_hash(access_token),)).fetchone()
    return Caller(*row) if row else None


# --- 4. Apps conectadas -----------------------------------------------------------------------

@dataclass(frozen=True)
class ConnectedApp:
    id: int
    name: str
    connected_at: datetime
    last_used_at: datetime
    moves: int            # cuántos movimientos anotó (siguen en tus movimientos)
    pending: int          # de esos, cuántos esperan tu OK


def apps(user_id: int) -> list[ConnectedApp]:
    with user_transaction(user_id) as conn:
        grants = conn.execute("SELECT id, client_id, name, create_date, last_used_at FROM oauth_grants()").fetchall()
        counts = {r[0]: (r[1], r[2]) for r in conn.execute("""
            SELECT oauth_client_id, count(*), count(*) FILTER (WHERE state = 'draft')
              FROM account_move WHERE oauth_client_id = ANY(%s) GROUP BY oauth_client_id""",
                                                            ([g[1] for g in grants],))}
    return [ConnectedApp(g[0], g[2], g[3], g[4], *counts.get(g[1], (0, 0))) for g in grants]


def disconnect(user_id: int, grant_id: int) -> bool:
    with user_transaction(user_id) as conn:
        return conn.execute("SELECT oauth_grant_revoke(%s)", (grant_id,)).fetchone()[0]
