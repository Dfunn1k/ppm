-- migrate:up
-- Límite de intentos (decisión de Dany, 24-dic-2026, opción 1A): el portero que, tras varias llaves
-- equivocadas, te hace esperar. Una fila por lo que se cuenta (entrar con un correo desde una conexión,
-- pedir enlaces para un correo, crear cuentas desde una conexión). Vive en la base para que sobreviva a
-- un reinicio de la API y valga igual con varias copias de ella.
--
-- La base no guarda el correo ni la dirección: solo la huella (sha256) de los dos juntos. La API no
-- toca la tabla: pasa por las funciones auth_*, como las sesiones (0005).

CREATE TABLE res_users_attempt (
  key_hash    text PRIMARY KEY,
  hits        integer NOT NULL CHECK (hits > 0),    -- cuántos van; uno más que el tope = se rechazó
  expires_at  timestamptz NOT NULL                  -- desde aquí la cuenta empieza de cero
);
CREATE INDEX ON res_users_attempt (expires_at);

-- Cuenta un intento ANTES de hacerlo, en un solo paso: cien pedidos a la vez no se cuelan. Devuelve 0 si
-- puede seguir, o cuántos segundos falta esperar. Al llegar al tope, la espera corre completa desde ahí;
-- los rechazados no la alargan.
CREATE FUNCTION auth_attempt_take(p_key_hash text, p_max integer, p_window interval)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  v_now     timestamptz := clock_timestamp();
  v_hits    integer;
  v_expires timestamptz;
BEGIN
  DELETE FROM res_users_attempt WHERE key_hash IN (   -- limpieza: lo vencido se va, sin esperar a nadie
    SELECT key_hash FROM res_users_attempt
     WHERE expires_at <= v_now AND key_hash <> p_key_hash LIMIT 100 FOR UPDATE SKIP LOCKED);
  INSERT INTO res_users_attempt AS a (key_hash, hits, expires_at)
  VALUES (p_key_hash, 1, v_now + p_window)
  ON CONFLICT (key_hash) DO UPDATE SET
    hits       = CASE WHEN a.expires_at <= v_now THEN 1 ELSE least(a.hits, p_max) + 1 END,
    expires_at = CASE WHEN a.expires_at <= v_now OR a.hits + 1 = p_max THEN v_now + p_window
                      ELSE a.expires_at END
  RETURNING hits, expires_at INTO v_hits, v_expires;
  IF v_hits <= p_max THEN
    RETURN 0;
  END IF;
  RETURN greatest(1, ceil(extract(epoch FROM v_expires - v_now)))::integer;
END $$;

-- Entró bien: sus fallos anteriores ya no cuentan
CREATE FUNCTION auth_attempt_clear(p_key_hash text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  DELETE FROM res_users_attempt WHERE key_hash = p_key_hash;
$$;

REVOKE ALL ON TABLE res_users_attempt FROM PUBLIC, ppm_app;
REVOKE ALL ON FUNCTION auth_attempt_take(text, integer, interval), auth_attempt_clear(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_attempt_take(text, integer, interval), auth_attempt_clear(text) TO ppm_app;

-- migrate:down
DROP FUNCTION auth_attempt_take(text, integer, interval), auth_attempt_clear(text);
DROP TABLE res_users_attempt;
