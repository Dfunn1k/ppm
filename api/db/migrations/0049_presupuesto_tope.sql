-- migrate:up
-- Presupuesto con tope y reparto (decisión «Presupuesto: un tope y su reparto», 1-dic-2026). Reemplaza
-- los sobres (0042–0044): se borra lo asignado, los sobres, qué cuentas entraban y el mes de inicio.
-- Los movimientos no cambian. Se guarda solo el plan: un tope al mes y cuánto va a cada grupo o
-- categoría, desde un mes hasta que otro plan lo reemplace. Lo gastado se calcula de los apuntes,
-- igual que Reportes › Gastos.

DROP FUNCTION budget_flows(date);
DROP FUNCTION budget_activity(date, date);
DROP FUNCTION budget_scope(bigint, date);
DROP TABLE account_budget_scope;
DROP FUNCTION check_budget_scope();
DROP TABLE account_budget_move;
DROP FUNCTION check_budget_move();
DROP TRIGGER trg_budget_post_for_group ON account_account;
DROP FUNCTION trg_budget_post_for_group();
DROP TABLE account_budget_post;
REVOKE UPDATE (budget_start) ON res_users FROM ppm_app;
ALTER TABLE res_users DROP COLUMN budget_start;

-- Cuánto cambió tu plata (efectivo, bancos, tarjetas, lo que debes a personas, cuotas por venir) en
-- cada asiento confirmado. Con esto se mide la edad del dinero (D9). Las cuentas son las de siempre:
-- budget_default_in, que ya no tiene interruptor.
CREATE FUNCTION money_flows(p_to date)
RETURNS TABLE (date date, move_id bigint, amount numeric)
LANGUAGE sql STABLE AS $$
  SELECT m.date, m.id, sum(l.balance)
    FROM account_move m
    JOIN account_move_line l ON l.move_id = m.id
   WHERE m.state = 'posted' AND m.date <= p_to AND budget_default_in(l.account_id)
   GROUP BY m.date, m.id
  HAVING sum(l.balance) <> 0
$$;
GRANT EXECUTE ON FUNCTION money_flows(date) TO ppm_app;

-- Un plan: el tope del mes, desde date_from hasta el mes antes del siguiente plan.
CREATE TABLE account_budget (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     integer NOT NULL DEFAULT current_user_id() REFERENCES res_users (id) ON DELETE CASCADE,
  date_from   date NOT NULL CHECK (extract(day FROM date_from) = 1),
  amount      numeric(14,2) NOT NULL CHECK (amount >= 0),
  create_date timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, date_from),
  UNIQUE (id, user_id)
);
SELECT ppm_enable_rls('account_budget');

-- Cuánto va a un grupo entero (cuenta todas sus categorías) o a una categoría.
CREATE TABLE account_budget_line (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     integer NOT NULL DEFAULT current_user_id() REFERENCES res_users (id) ON DELETE CASCADE,
  budget_id   bigint NOT NULL,
  account_id  bigint NOT NULL,
  amount      numeric(14,2) NOT NULL CHECK (amount > 0),
  UNIQUE (budget_id, account_id),
  FOREIGN KEY (budget_id, user_id)  REFERENCES account_budget (id, user_id) ON DELETE CASCADE,
  FOREIGN KEY (account_id, user_id) REFERENCES account_account (id, user_id) ON DELETE CASCADE
);
SELECT ppm_enable_rls('account_budget_line');

-- Solo categorías de gasto, y un grupo entero o sus categorías, no las dos cosas: así nada se cuenta
-- dos veces.
CREATE FUNCTION check_budget_line() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  a record;
BEGIN
  SELECT account_type, parent_id, name INTO a FROM account_account WHERE id = NEW.account_id;
  IF a.account_type IS DISTINCT FROM 'expense' THEN
    RAISE EXCEPTION 'El presupuesto se reparte entre categorías de gasto' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM account_budget_line x JOIN account_account c ON c.id = x.account_id
              WHERE x.budget_id = NEW.budget_id AND x.id IS DISTINCT FROM NEW.id
                AND (c.id = a.parent_id OR c.parent_id = NEW.account_id)) THEN
    RAISE EXCEPTION 'Pon el monto al grupo entero o a sus categorías, no a los dos'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_budget_line
  BEFORE INSERT OR UPDATE ON account_budget_line
  FOR EACH ROW EXECUTE FUNCTION check_budget_line();

-- migrate:down
DROP TRIGGER trg_budget_line ON account_budget_line;
DROP FUNCTION check_budget_line();
DROP TABLE account_budget_line;
DROP TABLE account_budget;
DROP FUNCTION money_flows(date);

-- Los sobres como quedaron en 0044, vacíos.
ALTER TABLE res_users ADD COLUMN budget_start date CHECK (extract(day FROM budget_start) = 1);
GRANT UPDATE (budget_start) ON res_users TO ppm_app;

CREATE TABLE account_budget_post (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     integer NOT NULL DEFAULT current_user_id() REFERENCES res_users (id) ON DELETE CASCADE,
  kind        text NOT NULL CHECK (kind IN ('expense', 'saving')),
  account_id  bigint UNIQUE,
  name        text CHECK (btrim(name) <> ''),
  icon        text CHECK (icon ~ '^[a-z0-9_]+$'),
  color       smallint CHECK (color BETWEEN 0 AND 11),
  system_role text CHECK (system_role IN ('patrimony')),
  active      boolean NOT NULL DEFAULT true,
  create_date timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, user_id),
  UNIQUE (user_id, system_role),
  CHECK ((kind = 'expense') = (account_id IS NOT NULL)),
  CHECK ((kind = 'saving') = (name IS NOT NULL)),
  CHECK (system_role IS NULL OR kind = 'saving'),
  FOREIGN KEY (account_id, user_id) REFERENCES account_account (id, user_id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX account_budget_post_saving_name ON account_budget_post (user_id, lower(name)) WHERE active;
SELECT ppm_enable_rls('account_budget_post');

CREATE FUNCTION trg_budget_post_for_group() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.account_type = 'expense' AND NEW.parent_id IS NULL THEN
    INSERT INTO account_budget_post (user_id, kind, account_id) VALUES (NEW.user_id, 'expense', NEW.id)
    ON CONFLICT (account_id) DO NOTHING;
  END IF;
  RETURN NULL;
END $$;

CREATE TRIGGER trg_budget_post_for_group
  AFTER INSERT ON account_account
  FOR EACH ROW EXECUTE FUNCTION trg_budget_post_for_group();

INSERT INTO account_budget_post (user_id, kind, account_id)
SELECT user_id, 'expense', id FROM account_account WHERE account_type = 'expense' AND parent_id IS NULL;

CREATE TABLE account_budget_move (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id      integer NOT NULL DEFAULT current_user_id() REFERENCES res_users (id) ON DELETE CASCADE,
  month        date NOT NULL CHECK (extract(day FROM month) = 1),
  from_post_id bigint,
  to_post_id   bigint,
  amount       numeric(14,2) NOT NULL CHECK (amount > 0),
  source       text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'cover', 'fill', 'start')),
  create_date  timestamptz NOT NULL DEFAULT now(),
  CHECK (from_post_id IS DISTINCT FROM to_post_id),
  CHECK (from_post_id IS NOT NULL OR to_post_id IS NOT NULL),
  FOREIGN KEY (from_post_id, user_id) REFERENCES account_budget_post (id, user_id) ON DELETE CASCADE,
  FOREIGN KEY (to_post_id, user_id)   REFERENCES account_budget_post (id, user_id) ON DELETE CASCADE
);
CREATE INDEX account_budget_move_month ON account_budget_move (user_id, month);
SELECT ppm_enable_rls('account_budget_move');

CREATE FUNCTION check_budget_move() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  v_start date;
BEGIN
  IF TG_OP = 'INSERT' THEN
    SELECT budget_start INTO v_start FROM res_users WHERE id = NEW.user_id;
    IF v_start IS NULL OR NEW.month < v_start THEN
      RAISE EXCEPTION 'Ese mes es de antes de que empezara tu presupuesto' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN coalesce(NEW, OLD);
END $$;

CREATE TRIGGER trg_budget_move
  BEFORE INSERT OR DELETE OR UPDATE ON account_budget_move
  FOR EACH ROW EXECUTE FUNCTION check_budget_move();

CREATE TABLE account_budget_scope (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     integer NOT NULL DEFAULT current_user_id() REFERENCES res_users (id) ON DELETE CASCADE,
  account_id  bigint NOT NULL,
  date_from   date NOT NULL,
  on_budget   boolean NOT NULL,
  post_id     bigint,
  UNIQUE (account_id, date_from),
  CHECK (NOT on_budget OR post_id IS NULL),
  FOREIGN KEY (account_id, user_id) REFERENCES account_account (id, user_id) ON DELETE CASCADE,
  FOREIGN KEY (post_id, user_id) REFERENCES account_budget_post (id, user_id) ON DELETE SET NULL (post_id)
);
SELECT ppm_enable_rls('account_budget_scope');

CREATE FUNCTION check_budget_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'DELETE' THEN
    IF NOT EXISTS (SELECT 1 FROM account_account a WHERE a.id = NEW.account_id
                     AND a.account_type IN ('asset', 'liability') AND a.system_role IS NULL) THEN
      RAISE EXCEPTION 'Esa cuenta no se puede sacar ni meter al presupuesto' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.post_id IS NOT NULL
       AND (SELECT kind FROM account_budget_post WHERE id = NEW.post_id) <> 'saving' THEN
      RAISE EXCEPTION 'Lo que pasas a una cuenta fuera del presupuesto sale de un sobre de ahorro'
        USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN coalesce(NEW, OLD);
END $$;

CREATE TRIGGER trg_budget_scope
  BEFORE INSERT OR UPDATE OR DELETE ON account_budget_scope
  FOR EACH ROW EXECUTE FUNCTION check_budget_scope();

CREATE FUNCTION budget_scope(p_account bigint, p_date date, OUT on_budget boolean, OUT post_id bigint)
LANGUAGE sql STABLE AS $$
  SELECT coalesce(s.on_budget, budget_default_in(p_account)), s.post_id
    FROM (SELECT 1) one
    LEFT JOIN LATERAL (SELECT x.on_budget, x.post_id FROM account_budget_scope x
                        WHERE x.account_id = p_account AND x.date_from <= p_date
                        ORDER BY x.date_from DESC LIMIT 1) s ON true
$$;

CREATE FUNCTION budget_activity(p_from date, p_to date)
RETURNS TABLE (move_id bigint, date date, bucket text, post_id bigint, amount numeric)
LANGUAGE sql STABLE AS $$
  WITH l AS (
    SELECT l.move_id, m.date, l.account_id, l.balance, a.account_type, a.system_role,
           coalesce(a.parent_id, a.id) AS root, s.on_budget, s.post_id AS link
      FROM account_move m
      JOIN account_move_line l ON l.move_id = m.id
      JOIN account_account a   ON a.id = l.account_id
     CROSS JOIN LATERAL budget_scope(l.account_id, m.date) s
     WHERE m.state = 'posted' AND m.date BETWEEN p_from AND p_to
  ), touching AS (
    SELECT l.move_id FROM l GROUP BY l.move_id HAVING bool_or(l.on_budget)
  ), deferral AS (
    SELECT coalesce(c.parent_id, c.id) AS root, x.move AS move_id
      FROM account_deferral d
      JOIN account_account c ON c.id = d.category_account_id
     CROSS JOIN LATERAL (VALUES (d.move_id), (d.cancel_move_id)) x (move)
     WHERE x.move IS NOT NULL AND d.kind = 'expense'
  ), patrimony AS (
    SELECT id FROM account_budget_post WHERE system_role = 'patrimony'
  )
  SELECT l.move_id, l.date,
         CASE WHEN p.id IS NOT NULL THEN 'post'
              WHEN l.system_role = 'suspense' THEN 'suspense'
              ELSE 'unassigned' END,
         p.id, -l.balance
    FROM l
    JOIN touching t USING (move_id)
    LEFT JOIN deferral d ON d.move_id = l.move_id AND l.system_role = 'prepaid'
    LEFT JOIN account_budget_post p ON p.id = CASE
         WHEN l.account_type = 'expense' THEN (SELECT g.id FROM account_budget_post g WHERE g.account_id = l.root)
         WHEN l.system_role = 'prepaid' THEN (SELECT g.id FROM account_budget_post g WHERE g.account_id = d.root)
         WHEN l.system_role IS NULL AND l.account_type IN ('asset', 'liability') AND l.balance > 0
           THEN coalesce(l.link, (SELECT id FROM patrimony))
         END
   WHERE NOT l.on_budget
$$;

CREATE FUNCTION budget_flows(p_to date)
RETURNS TABLE (date date, move_id bigint, amount numeric)
LANGUAGE sql STABLE AS $$
  SELECT m.date, m.id, sum(l.balance)
    FROM account_move m
    JOIN account_move_line l ON l.move_id = m.id
   CROSS JOIN LATERAL budget_scope(l.account_id, m.date) s
   WHERE m.state = 'posted' AND m.date <= p_to AND s.on_budget
   GROUP BY m.date, m.id
  HAVING sum(l.balance) <> 0
  UNION ALL
  SELECT x.date_from, NULL,
         (CASE WHEN x.on_budget THEN 1 ELSE -1 END) * coalesce((
           SELECT sum(l.balance) FROM account_move_line l JOIN account_move m ON m.id = l.move_id
            WHERE l.account_id = x.account_id AND m.state = 'posted' AND m.date < x.date_from), 0)
    FROM account_budget_scope x
   WHERE x.date_from <= p_to
     AND x.on_budget IS DISTINCT FROM (budget_scope(x.account_id, x.date_from - 1)).on_budget
$$;

GRANT EXECUTE ON FUNCTION budget_scope(bigint, date), budget_activity(date, date), budget_flows(date) TO ppm_app;
