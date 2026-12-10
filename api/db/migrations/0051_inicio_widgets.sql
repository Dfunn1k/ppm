-- migrate:up
-- Tu Inicio con widgets (boceto Caso32, 9-dic): qué widgets ves debajo del saldo, en qué orden y de qué
-- tamaño. Una lista [{"id": "pending", "size": "m"}, …] que valida la API; NULL = el Inicio de siempre.
-- Se guarda en la cuenta (1A): el mismo Inicio en el celular y en la computadora.
ALTER TABLE res_users ADD COLUMN home_layout jsonb
  CONSTRAINT res_users_home_layout_array CHECK (home_layout IS NULL OR jsonb_typeof(home_layout) = 'array');

-- Quien había escondido la tarjeta del presupuesto (0043) arranca con el Inicio de siempre sin ese widget;
-- Para mayo queda mediano, como lo veía.
UPDATE res_users SET home_layout = '[{"id": "pending", "size": "m"}, {"id": "saved", "size": "m"},
  {"id": "spending", "size": "m"}, {"id": "accounts", "size": "m"}, {"id": "recent", "size": "m"}]'
 WHERE NOT home_budget;

REVOKE UPDATE (home_budget) ON res_users FROM ppm_app;
ALTER TABLE res_users DROP COLUMN home_budget;
GRANT UPDATE (home_layout) ON res_users TO ppm_app;

-- migrate:down
ALTER TABLE res_users ADD COLUMN home_budget boolean NOT NULL DEFAULT true;
UPDATE res_users SET home_budget = false
 WHERE home_layout IS NOT NULL AND NOT home_layout @> '[{"id": "budget"}]';
GRANT UPDATE (home_budget) ON res_users TO ppm_app;
REVOKE UPDATE (home_layout) ON res_users FROM ppm_app;
ALTER TABLE res_users DROP COLUMN home_layout;
