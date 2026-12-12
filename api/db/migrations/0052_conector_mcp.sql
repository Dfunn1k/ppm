-- migrate:up
-- Claude en PPM (boceto Caso35, 12-dic): un conector MCP para que Claude vea tus cuentas y anote
-- movimientos por confirmar, también desde claude.ai y el celular. PPM hace de portero con OAuth 2.1:
--
--   oauth_client  las apps que se registraron solas (registro dinámico, RFC 7591): Claude, por ejemplo.
--                 Son de todos, como un directorio; no dan acceso a nada por sí mismas.
--   oauth_grant   «Apps conectadas»: la tarjeta de acceso que le diste a una app. Desconectar la borra.
--   oauth_code    el código de un solo uso que vuelve a la app al tocar «Permitir» (5 minutos).
--   oauth_token   las llaves de la app: la de acceso (1 hora) y la de renovar (30 días sin uso).
--
-- Igual que las sesiones (0005): la API no toca estas tablas, pasa por las funciones oauth_*, que
-- corren como dueño porque varias se usan antes de saber quién es la persona. La base guarda solo la
-- huella (sha256) de cada código y cada llave.
--
-- account_move.oauth_client_id dice qué app anotó un movimiento (1A: se nota en la fila y se filtra).

CREATE TABLE oauth_client (
  id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  client_id     text NOT NULL UNIQUE,                 -- el que la app usa en cada pedido (público)
  secret_hash   text,                                 -- huella del secreto; NULL = app pública (solo PKCE)
  name          text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  redirect_uris text[] NOT NULL CHECK (cardinality(redirect_uris) BETWEEN 1 AND 10),
  create_date   timestamptz NOT NULL DEFAULT now(),
  granted       boolean NOT NULL DEFAULT false        -- alguien la dejó entrar alguna vez (y pudo anotar)
);

CREATE TABLE oauth_grant (
  id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id      integer NOT NULL REFERENCES res_users (id) ON DELETE CASCADE,
  client_id    integer NOT NULL REFERENCES oauth_client (id) ON DELETE CASCADE,
  create_date  timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, client_id)
);

CREATE TABLE oauth_code (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  grant_id       integer NOT NULL REFERENCES oauth_grant (id) ON DELETE CASCADE,
  code_hash      text NOT NULL UNIQUE,
  redirect_uri   text NOT NULL,
  code_challenge text NOT NULL,                       -- PKCE S256
  resource       text,
  expires_at     timestamptz NOT NULL,
  used_at        timestamptz
);
CREATE INDEX oauth_code_grant ON oauth_code (grant_id);

CREATE TABLE oauth_token (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  grant_id   integer NOT NULL REFERENCES oauth_grant (id) ON DELETE CASCADE,
  kind       text NOT NULL CHECK (kind IN ('access', 'refresh')),
  token_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL
);
CREATE INDEX oauth_token_grant ON oauth_token (grant_id);

-- Qué app anotó el movimiento. Si la app se borra del directorio, el movimiento se queda sin marca.
ALTER TABLE account_move ADD COLUMN oauth_client_id integer REFERENCES oauth_client (id) ON DELETE SET NULL;
CREATE INDEX account_move_oauth_client ON account_move (oauth_client_id) WHERE oauth_client_id IS NOT NULL;

-- El nombre de la app se muestra en las filas («Claude»): la API lo lee; nada más del directorio
GRANT SELECT (id, name) ON oauth_client TO ppm_app;

-- Registro dinámico: cualquiera puede registrar una app; no le da acceso a nada
CREATE FUNCTION oauth_client_register(p_client_id text, p_secret_hash text, p_name text, p_redirect_uris text[])
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  -- Limpieza: el registro es abierto, así que se van las apps de más de un día a las que nadie dejó
  -- entrar. Las que alguna vez entraron se quedan, para que sus movimientos sigan diciendo quién los anotó.
  DELETE FROM oauth_client WHERE NOT granted AND create_date < now() - interval '1 day';
  INSERT INTO oauth_client (client_id, secret_hash, name, redirect_uris)
  VALUES (p_client_id, p_secret_hash, p_name, p_redirect_uris);
$$;

CREATE FUNCTION oauth_client_get(p_client_id text)
RETURNS TABLE (id integer, name text, redirect_uris text[], secret_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT id, name, redirect_uris, secret_hash FROM oauth_client WHERE client_id = p_client_id;
$$;

-- «Permitir»: la persona en la sesión le da (o le renueva) la tarjeta a la app y sale un código
CREATE FUNCTION oauth_code_create(p_client integer, p_code_hash text, p_redirect_uri text,
                                  p_challenge text, p_resource text, p_expires timestamptz)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_grant integer;
BEGIN
  INSERT INTO oauth_grant (user_id, client_id) VALUES (current_user_id(), p_client)
  ON CONFLICT (user_id, client_id) DO UPDATE SET last_used_at = now()
  RETURNING id INTO v_grant;
  UPDATE oauth_client SET granted = true WHERE id = p_client AND NOT granted;
  DELETE FROM oauth_code WHERE grant_id = v_grant AND expires_at <= now();   -- limpieza
  INSERT INTO oauth_code (grant_id, code_hash, redirect_uri, code_challenge, resource, expires_at)
  VALUES (v_grant, p_code_hash, p_redirect_uri, p_challenge, p_resource, p_expires);
END $$;

-- Canjear el código (una sola vez). Un código usado dos veces es señal de robo: se corta la tarjeta.
CREATE FUNCTION oauth_code_redeem(p_code_hash text, p_client integer)
RETURNS TABLE (grant_id integer, redirect_uri text, code_challenge text, resource text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r oauth_code;
BEGIN
  SELECT c.* INTO r FROM oauth_code c JOIN oauth_grant g ON g.id = c.grant_id
   WHERE c.code_hash = p_code_hash AND g.client_id = p_client FOR UPDATE OF c;
  IF NOT FOUND OR r.expires_at <= now() THEN
    RETURN;
  END IF;
  IF r.used_at IS NOT NULL THEN
    DELETE FROM oauth_grant WHERE id = r.grant_id;
    RETURN;
  END IF;
  UPDATE oauth_code SET used_at = now() WHERE id = r.id;
  RETURN QUERY SELECT r.grant_id, r.redirect_uri, r.code_challenge, r.resource;
END $$;

-- Entregar un par de llaves nuevo a la tarjeta
CREATE FUNCTION oauth_token_issue(p_grant integer, p_access_hash text, p_access_expires timestamptz,
                                  p_refresh_hash text, p_refresh_expires timestamptz)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  DELETE FROM oauth_token WHERE grant_id = p_grant AND expires_at <= now();   -- limpieza
  INSERT INTO oauth_token (grant_id, kind, token_hash, expires_at)
  VALUES (p_grant, 'access', p_access_hash, p_access_expires),
         (p_grant, 'refresh', p_refresh_hash, p_refresh_expires);
  UPDATE oauth_grant SET last_used_at = now() WHERE id = p_grant;
$$;

-- Renovar: la llave de renovar se usa una vez y se cambia por otra (rotación)
CREATE FUNCTION oauth_refresh_redeem(p_hash text, p_client integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_grant integer;
BEGIN
  DELETE FROM oauth_token t USING oauth_grant g, res_users u
   WHERE t.token_hash = p_hash AND t.kind = 'refresh' AND t.expires_at > now()
     AND g.id = t.grant_id AND g.client_id = p_client AND u.id = g.user_id AND u.active
  RETURNING t.grant_id INTO v_grant;
  RETURN v_grant;
END $$;

-- Cada pedido de la app: ¿de quién es esta llave de acceso, y sigue vigente?
CREATE FUNCTION oauth_access_user(p_hash text)
RETURNS TABLE (user_id integer, client_id integer, client_name text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_grant integer;
BEGIN
  SELECT t.grant_id INTO v_grant
    FROM oauth_token t JOIN oauth_grant g ON g.id = t.grant_id JOIN res_users u ON u.id = g.user_id AND u.active
   WHERE t.token_hash = p_hash AND t.kind = 'access' AND t.expires_at > now();
  IF v_grant IS NULL THEN
    RETURN;
  END IF;
  UPDATE oauth_grant SET last_used_at = now() WHERE id = v_grant AND last_used_at < now() - interval '1 minute';
  RETURN QUERY SELECT g.user_id, g.client_id, c.name
                 FROM oauth_grant g JOIN oauth_client c ON c.id = g.client_id WHERE g.id = v_grant;
END $$;

-- Revocar una llave (RFC 7009): la de acceso o la de renovar, solo de esa app
CREATE FUNCTION oauth_token_revoke(p_hash text, p_client integer)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  DELETE FROM oauth_token t USING oauth_grant g
   WHERE t.token_hash = p_hash AND g.id = t.grant_id AND g.client_id = p_client;
$$;

-- Apps conectadas de quien está en la sesión
CREATE FUNCTION oauth_grants()
RETURNS TABLE (id integer, client_id integer, name text, create_date timestamptz, last_used_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT g.id, g.client_id, c.name, g.create_date, g.last_used_at
    FROM oauth_grant g JOIN oauth_client c ON c.id = g.client_id
   WHERE g.user_id = current_user_id()
     AND EXISTS (SELECT 1 FROM oauth_token t WHERE t.grant_id = g.id AND t.expires_at > now())
   ORDER BY g.create_date;
$$;

-- Desconectar: borra la tarjeta y sus llaves. Lo que la app anotó se queda.
CREATE FUNCTION oauth_grant_revoke(p_id integer)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  DELETE FROM oauth_grant WHERE id = p_id AND user_id = current_user_id();
  RETURN FOUND;
END $$;

DO $$
DECLARE f regprocedure;
BEGIN
  FOR f IN SELECT p.oid::regprocedure FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace AND p.proname LIKE 'oauth\_%'
  LOOP
    EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
    EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ppm_app', f);
  END LOOP;
END $$;

-- Cerrar sesión en todos lados, cambiar la contraseña o recuperarla también desconecta las apps
-- (respuesta 3 del boceto): si alguien entró a tu cuenta, no queda ninguna puerta abierta.
CREATE OR REPLACE FUNCTION auth_session_delete_all()
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n integer;
BEGIN
  DELETE FROM res_users_session WHERE user_id = current_user_id();
  GET DIAGNOSTICS n = ROW_COUNT;
  DELETE FROM oauth_grant WHERE user_id = current_user_id();
  RETURN n;
END $$;

CREATE OR REPLACE FUNCTION auth_password_set(p_password text, p_keep_token_hash text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE res_users SET password = p_password WHERE id = current_user_id();
  DELETE FROM res_users_session
   WHERE user_id = current_user_id() AND token_hash IS DISTINCT FROM p_keep_token_hash;
  DELETE FROM oauth_grant WHERE user_id = current_user_id();
$$;

CREATE OR REPLACE FUNCTION auth_reset_confirm(p_token_hash text, p_password text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_user integer;
BEGIN
  UPDATE res_users_token SET used_at = now()
   WHERE token_hash = p_token_hash AND purpose = 'reset'
     AND used_at IS NULL AND expires_at > now()
  RETURNING user_id INTO v_user;
  IF v_user IS NULL THEN
    RETURN false;
  END IF;
  UPDATE res_users SET password = p_password WHERE id = v_user;
  DELETE FROM res_users_session WHERE user_id = v_user;
  DELETE FROM oauth_grant WHERE user_id = v_user;
  RETURN true;
END $$;

-- migrate:down
CREATE OR REPLACE FUNCTION auth_session_delete_all()
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n integer;
BEGIN
  DELETE FROM res_users_session WHERE user_id = current_user_id();
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

CREATE OR REPLACE FUNCTION auth_password_set(p_password text, p_keep_token_hash text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE res_users SET password = p_password WHERE id = current_user_id();
  DELETE FROM res_users_session
   WHERE user_id = current_user_id() AND token_hash IS DISTINCT FROM p_keep_token_hash;
$$;

CREATE OR REPLACE FUNCTION auth_reset_confirm(p_token_hash text, p_password text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_user integer;
BEGIN
  UPDATE res_users_token SET used_at = now()
   WHERE token_hash = p_token_hash AND purpose = 'reset'
     AND used_at IS NULL AND expires_at > now()
  RETURNING user_id INTO v_user;
  IF v_user IS NULL THEN
    RETURN false;
  END IF;
  UPDATE res_users SET password = p_password WHERE id = v_user;
  DELETE FROM res_users_session WHERE user_id = v_user;
  RETURN true;
END $$;

DROP FUNCTION oauth_client_register(text, text, text, text[]), oauth_client_get(text),
              oauth_code_create(integer, text, text, text, text, timestamptz), oauth_code_redeem(text, integer),
              oauth_token_issue(integer, text, timestamptz, text, timestamptz), oauth_refresh_redeem(text, integer),
              oauth_access_user(text), oauth_token_revoke(text, integer), oauth_grants(), oauth_grant_revoke(integer);
REVOKE SELECT (id, name) ON oauth_client FROM ppm_app;
DROP INDEX account_move_oauth_client;
ALTER TABLE account_move DROP COLUMN oauth_client_id;
DROP TABLE oauth_token, oauth_code, oauth_grant, oauth_client;
