"""El portero para apps como Claude (OAuth 2.1, boceto Caso35) y Mi cuenta › Apps conectadas.

Las puertas que usan las apps (descubrir, registrarse, pedir entrar, canjear y renovar llaves) no
salen en el esquema: la web no las llama. Las que sí usa la web: la pregunta «¿Dejas que … entre?»,
la respuesta, y la lista de apps conectadas con «Desconectar»."""

import base64
import binascii
import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import oauth, users
from app.config import get_settings
from app.routes.deps import CurrentSession, current_session

router = APIRouter(tags=["apps conectadas"])

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _error(e: oauth.OAuthError) -> JSONResponse:
    headers = dict(NO_STORE)
    if e.status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="PPM"'
    return JSONResponse({"error": e.error, "error_description": e.description}, e.status, headers=headers)


# --- Descubrir ---------------------------------------------------------------------------------

@router.get("/.well-known/oauth-authorization-server", include_in_schema=False)
def authorization_server() -> JSONResponse:
    return JSONResponse(oauth.authorization_metadata())


@router.get("/.well-known/oauth-protected-resource", include_in_schema=False)
@router.get("/.well-known/oauth-protected-resource/api/mcp", include_in_schema=False)
def protected_resource() -> JSONResponse:
    return JSONResponse(oauth.resource_metadata())


# --- Registrarse (RFC 7591) ---------------------------------------------------------------------

class RegisterIn(BaseModel):
    redirect_uris: list[Annotated[str, Field(max_length=500)]] = Field(max_length=10)
    client_name: Annotated[str, Field(max_length=200)] | None = None
    token_endpoint_auth_method: str | None = None


@router.post("/oauth/register", include_in_schema=False)
def register(body: RegisterIn) -> JSONResponse:
    try:
        r = oauth.register(body.client_name, body.redirect_uris, body.token_endpoint_auth_method)
    except oauth.OAuthError as e:
        return _error(e)
    out = {"client_id": r.client_id, "client_id_issued_at": int(dt.datetime.now(dt.UTC).timestamp()),
           "client_name": r.name, "redirect_uris": r.redirect_uris, "token_endpoint_auth_method": r.auth_method,
           "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": oauth.SCOPE}
    if r.client_secret:
        out |= {"client_secret": r.client_secret, "client_secret_expires_at": 0}
    return JSONResponse(out, status.HTTP_201_CREATED, headers=NO_STORE)


# --- Pedir entrar ------------------------------------------------------------------------------

def _check(client_id: str | None, redirect_uri: str | None, response_type: str | None, code_challenge: str | None,
           code_challenge_method: str | None, state: str | None, resource: str | None) -> oauth.Request:
    return oauth.check(client_id, redirect_uri, response_type, code_challenge, code_challenge_method, state, resource)


BAD_CLIENT = "Esta app no está bien configurada para entrar a PPM. Vuelve a agregar el conector."


@router.get("/oauth/authorize", include_in_schema=False)
def authorize(request: Request, client_id: str | None = None, redirect_uri: str | None = None,
              response_type: str | None = None, code_challenge: str | None = None,
              code_challenge_method: str | None = None, state: str | None = None,
              resource: str | None = None) -> Response:
    """Revisa el pedido y lleva a la pregunta en la web, con los mismos datos."""
    try:
        _check(client_id, redirect_uri, response_type, code_challenge, code_challenge_method, state, resource)
    except oauth.BadClient:
        return PlainTextResponse(BAD_CLIENT, status.HTTP_400_BAD_REQUEST)
    except oauth.OAuthError as e:
        if e.back is None:
            raise
        return RedirectResponse(oauth.back_to(e.back, error=e.error, error_description=e.description), 302)
    return RedirectResponse(f"{get_settings().app_url}/conectar?{request.url.query}", 302)


class AuthorizeIn(BaseModel):
    """Los datos del pedido, tal como llegaron a /conectar."""
    client_id: Annotated[str, Field(max_length=200)]
    redirect_uri: Annotated[str, Field(max_length=500)] | None = None
    response_type: Annotated[str, Field(max_length=20)] | None = None
    code_challenge: Annotated[str, Field(max_length=200)] | None = None
    code_challenge_method: Annotated[str, Field(max_length=20)] | None = None
    state: Annotated[str, Field(max_length=1000)] | None = None
    resource: Annotated[str, Field(max_length=500)] | None = None


class AuthorizeOut(BaseModel):
    app: str                 # el nombre con que se registró («Claude»)
    host: str                # desde dónde lo pide (claude.ai)
    email: str               # como quién entra
    name: str


class DecisionIn(AuthorizeIn):
    allow: bool


class DecisionOut(BaseModel):
    redirect: str            # adónde va el navegador: de vuelta a la app


def _request(body: AuthorizeIn) -> oauth.Request:
    try:
        return _check(body.client_id, body.redirect_uri, body.response_type, body.code_challenge,
                      body.code_challenge_method, body.state, body.resource)
    except (oauth.BadClient, oauth.OAuthError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, BAD_CLIENT) from None


@router.post("/oauth/request", summary="La pregunta «¿Dejas que … entre a tu PPM?»")
def ask(body: AuthorizeIn, session: CurrentSession = Depends(current_session)) -> AuthorizeOut:
    r = _request(body)
    me = users.get_me(session.user_id)
    return AuthorizeOut(app=r.client.name, host=r.host, email=me.email, name=me.name)


@router.post("/oauth/decision", summary="Permitir o no permitir que una app entre")
def decide(body: DecisionIn, session: CurrentSession = Depends(current_session)) -> DecisionOut:
    r = _request(body)
    return DecisionOut(redirect=oauth.approve(session.user_id, r) if body.allow else oauth.deny(r))


# --- Las llaves --------------------------------------------------------------------------------

def _client_auth(authorization: str | None, client_id: str | None, client_secret: str | None) -> oauth.Client:
    """La app se identifica con Basic o en el formulario (o solo con su client_id, si es pública)."""
    if authorization and authorization.lower().startswith("basic "):
        try:
            client_id, _, client_secret = base64.b64decode(authorization[6:]).decode().partition(":")
        except (binascii.Error, UnicodeDecodeError):
            raise oauth.OAuthError("invalid_client", "La app no se identificó bien", 401) from None
    return oauth.authenticate(client_id, client_secret)


@router.post("/oauth/token", include_in_schema=False)
def token(grant_type: Annotated[str, Form()], code: Annotated[str | None, Form()] = None,
          redirect_uri: Annotated[str | None, Form()] = None, code_verifier: Annotated[str | None, Form()] = None,
          refresh_token: Annotated[str | None, Form()] = None, client_id: Annotated[str | None, Form()] = None,
          client_secret: Annotated[str | None, Form()] = None,
          authorization: Annotated[str | None, Header()] = None) -> JSONResponse:
    try:
        client = _client_auth(authorization, client_id, client_secret)
        if grant_type == "authorization_code":
            t = oauth.exchange(client, code, redirect_uri, code_verifier)
        elif grant_type == "refresh_token":
            t = oauth.refresh(client, refresh_token)
        else:
            raise oauth.OAuthError("unsupported_grant_type", "Solo authorization_code y refresh_token")
    except oauth.OAuthError as e:
        return _error(e)
    return JSONResponse({"access_token": t.access_token, "token_type": "Bearer", "expires_in": t.expires_in,
                         "refresh_token": t.refresh_token, "scope": oauth.SCOPE}, headers=NO_STORE)


@router.post("/oauth/revoke", include_in_schema=False)
def revoke(token: Annotated[str | None, Form()] = None, client_id: Annotated[str | None, Form()] = None,
           client_secret: Annotated[str | None, Form()] = None,
           authorization: Annotated[str | None, Header()] = None) -> Response:
    try:
        oauth.revoke(_client_auth(authorization, client_id, client_secret), token)
    except oauth.OAuthError as e:
        return _error(e)
    return Response(status_code=status.HTTP_200_OK)


# --- Mi cuenta › Apps conectadas ---------------------------------------------------------------

class ConnectedAppOut(BaseModel):
    id: int
    name: str
    connected_at: dt.datetime
    last_used_at: dt.datetime
    moves: int
    pending: int


class AppsOut(BaseModel):
    connector_url: str       # lo que se pega en Claude › Agregar conector
    apps: list[ConnectedAppOut]


@router.get("/me/apps", summary="Apps conectadas")
def apps(session: CurrentSession = Depends(current_session)) -> AppsOut:
    return AppsOut(connector_url=oauth.resource_url(),
                   apps=[ConnectedAppOut(**vars(a)) for a in oauth.apps(session.user_id)])


@router.delete("/me/apps/{grant_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Desconectar una app")
def disconnect(grant_id: int, session: CurrentSession = Depends(current_session)) -> Response:
    if not oauth.disconnect(session.user_id, grant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Esa app ya no está conectada")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
