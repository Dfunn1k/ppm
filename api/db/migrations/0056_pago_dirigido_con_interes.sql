-- migrate:up
-- Pago dirigido, lo que faltaba (elegido por Claude con permiso de Dany, 31-dic-2026):
-- 1) También en una compra TUYA con interés. Al pagar antes, el banco cobra menos interés: la persona
--    escribe lo que falta según el banco, y la diferencia es interés que no se cobra. Baja lo que debe
--    la tarjeta y «Cuotas por venir» (un asiento aparte, con la fecha del pago, como al cancelar las
--    cuotas) y baja cada cuota que falta: ese gasto ya no llega. Lo pagado sigue tachado con lápiz.
-- 2) Puede quedar por confirmar (lo anota Claude): lleva apuntado qué tacharía de cada cuota, y recién
--    al confirmarlo se tacha.
-- 3) Arreglo: con una cuota pagada a medias, el estado de cuenta trae capital + interés de lo que quedó
--    de ella, no de la cuota entera, y la importación fallaba.

ALTER TABLE account_installment_prepayment
  ADD COLUMN interest         numeric(14,2) NOT NULL DEFAULT 0 CHECK (interest >= 0),   -- lo que el banco ya no cobra
  ADD COLUMN interest_move_id bigint UNIQUE,                                            -- su asiento
  ADD COLUMN applied          boolean NOT NULL DEFAULT true,    -- ya tachó las cuotas (los de antes, todos)
  ADD FOREIGN KEY (interest_move_id, user_id) REFERENCES account_move (id, user_id) ON DELETE CASCADE;
ALTER TABLE account_installment_prepayment ALTER COLUMN applied SET DEFAULT false;
COMMENT ON COLUMN account_installment_prepayment.lines IS
  '[{"sequence": 1, "amount": 100.00, "interest": 5.10}, …]: lo pagado y el interés que se quita de cada cuota';

-- Una cuota tachada no cambia, salvo por otro pago dirigido
CREATE OR REPLACE FUNCTION check_line_prepaid() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF current_setting('ppm.prepay', true) IS DISTINCT FROM 'on'
     AND NEW.principal <> OLD.principal AND OLD.prepaid > 0 THEN
    RAISE EXCEPTION 'Esta compra tiene un pago dirigido: deshazlo primero' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

-- Tachar: cada cuota guarda lo pagado y baja el interés que ya no se cobra, con su asiento
CREATE FUNCTION apply_installment_prepayment(p_id bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
  r      record;
  x      record;
  v_last date;
  v_base numeric;
  v_move bigint;
BEGIN
  SELECT pp.*, pay.date AS paid_on, p.card_account_id, p.currency_id, p.cancel_move_id,
         buy.state AS bought, coalesce(buy.ref, 'la compra') AS ref
    INTO r
    FROM account_installment_prepayment pp
    JOIN account_move pay ON pay.id = pp.move_id AND pay.state = 'posted'
    JOIN account_installment_plan p ON p.id = pp.plan_id
    JOIN account_move buy ON buy.id = p.move_id
   WHERE pp.id = p_id AND NOT pp.applied;
  IF NOT FOUND THEN
    RETURN;      -- por confirmar, o ya tachado
  END IF;
  IF r.cancel_move_id IS NOT NULL THEN
    RAISE EXCEPTION 'Esas cuotas ya se cancelaron' USING ERRCODE = 'check_violation';
  END IF;
  IF r.bought <> 'posted' THEN
    RAISE EXCEPTION 'Confirma la compra primero: todavía no cuenta en la tarjeta' USING ERRCODE = 'check_violation';
  END IF;
  v_last := card_last_closing(r.card_account_id, user_today());

  PERFORM set_config('ppm.prepay', 'on', true);
  FOR x IN SELECT (j->>'sequence')::smallint AS sequence, (j->>'amount')::numeric AS amount,
                  coalesce((j->>'interest')::numeric, 0) AS interest
             FROM jsonb_array_elements(r.lines) j
  LOOP
    UPDATE account_installment_plan_line pl
       SET principal = pl.principal - x.interest, prepaid = pl.prepaid + x.amount
     WHERE pl.plan_id = r.plan_id AND pl.sequence = x.sequence AND pl.closing_date > v_last
       AND pl.principal - pl.prepaid >= x.amount + x.interest;
    IF NOT FOUND THEN     -- se anotó por confirmar y mientras tanto se facturó o se pagó otra parte
      RAISE EXCEPTION 'Las cuotas cambiaron desde que se anotó este pago: bórralo y regístralo de nuevo'
        USING ERRCODE = 'check_violation';
    END IF;
  END LOOP;
  PERFORM set_config('ppm.prepay', '', true);

  IF r.interest > 0 THEN
    v_base := round(r.interest * installment_plan_rate(r.plan_id), 2);
    INSERT INTO account_move (date, ref, state)
    VALUES (r.paid_on, format('Interés que no se cobra de %s', r.ref), 'draft') RETURNING id INTO v_move;   -- se confirma con sus apuntes ya puestos
    INSERT INTO account_move_line (move_id, account_id, name, debit, currency_id, amount_currency)
    VALUES (v_move, r.card_account_id, 'Interés que no se cobra', v_base, r.currency_id, r.interest);
    INSERT INTO account_move_line (move_id, account_id, name, credit, currency_id, amount_currency)
    VALUES (v_move, system_account('installments'), 'Interés que no se cobra', v_base, r.currency_id, -r.interest);
    UPDATE account_move SET state = 'posted' WHERE id = v_move;
  END IF;
  UPDATE account_installment_prepayment SET applied = true, interest_move_id = v_move WHERE id = p_id;
END $$;

-- Al confirmar el pago, por el camino que sea (el detalle, Pendientes o un extracto), se tacha
CREATE FUNCTION apply_prepayment_on_post() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  PERFORM apply_installment_prepayment(id) FROM account_installment_prepayment WHERE move_id = NEW.id;
  RETURN NULL;
END $$;

CREATE TRIGGER trg_apply_prepayment_on_post
  AFTER UPDATE OF state ON account_move
  FOR EACH ROW WHEN (OLD.state = 'draft' AND NEW.state = 'posted')
  EXECUTE FUNCTION apply_prepayment_on_post();

-- La última cuota cierra en soles lo que la compra dejó: ahora también resta el interés que no se cobra
CREATE OR REPLACE FUNCTION write_installment_billing(p_move bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
  v_base smallint := (SELECT currency_id FROM res_users WHERE id = current_user_id());
  r      record;
  v_amt  numeric;
  v_int  numeric;
BEGIN
  SELECT pl.plan_id, pl.sequence, pl.principal, pl.interest, p.currency_id, p.expense_account_id,
         p.n_installments, p.move_id, p.card_account_id, installment_plan_rate(p.id) AS rate
    INTO r
    FROM account_move m
    JOIN account_installment_plan_line pl ON pl.plan_id = m.installment_plan_id AND pl.sequence = m.installment_sequence
    JOIN account_installment_plan p ON p.id = pl.plan_id
   WHERE m.id = p_move;
  DELETE FROM account_move_line WHERE move_id = p_move;
  IF r.sequence = r.n_installments THEN
    -- La última: lo que la compra dejó en soles menos lo que se llevaron las anteriores
    SELECT l.credit - coalesce((SELECT sum(round(o.principal * r.rate, 2)) FROM account_installment_plan_line o
                                 WHERE o.plan_id = r.plan_id AND o.sequence < r.sequence), 0)
                    - coalesce((SELECT sum(i.credit) FROM account_installment_prepayment x
                                  JOIN account_move_line i ON i.move_id = x.interest_move_id AND i.credit > 0
                                 WHERE x.plan_id = r.plan_id), 0)
      INTO v_amt
      FROM account_move_line l
     WHERE l.move_id = r.move_id AND l.account_id = r.card_account_id AND l.credit > 0;
  ELSE
    v_amt := round(r.principal * r.rate, 2);
  END IF;
  v_int := CASE WHEN r.interest > 0 THEN round(r.interest * r.rate, 2) ELSE 0 END;
  INSERT INTO account_move_line (move_id, account_id, name, credit, currency_id, amount_currency)
  VALUES (p_move, system_account('installments'), 'Cuota', v_amt, r.currency_id, -r.principal);
  INSERT INTO account_move_line (move_id, account_id, name, debit, currency_id, amount_currency)
  VALUES (p_move, r.expense_account_id, 'Cuota', v_amt - v_int, v_base, v_amt - v_int);
  IF v_int > 0 THEN
    INSERT INTO account_move_line (move_id, account_id, name, debit, currency_id, amount_currency)
    VALUES (p_move, system_account('interest'), 'Interés', v_int, v_base, v_int);
  END IF;
END $$;

-- Deshacer: cada cuota vuelve a lo que tenía y se van el pago y el interés que no se cobró. Si una de
-- esas cuotas ya se facturó, su gasto vuelve a ser el de la cuota entera
CREATE OR REPLACE FUNCTION undo_installment_prepayment() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  m record;
BEGIN
  IF OLD.applied AND EXISTS (SELECT 1 FROM account_installment_plan WHERE id = OLD.plan_id) THEN
    PERFORM set_config('ppm.prepay', 'on', true);
    UPDATE account_installment_plan_line pl
       SET prepaid = pl.prepaid - (x->>'amount')::numeric,
           principal = pl.principal + coalesce((x->>'interest')::numeric, 0)
      FROM jsonb_array_elements(OLD.lines) x
     WHERE pl.plan_id = OLD.plan_id AND pl.sequence = (x->>'sequence')::smallint;
    PERFORM set_config('ppm.prepay', '', true);
  END IF;
  DELETE FROM account_move WHERE id IN (OLD.move_id, OLD.interest_move_id);
  IF OLD.applied AND OLD.interest > 0 THEN
    FOR m IN SELECT b.id FROM account_move b JOIN account_installment_plan p ON p.id = b.installment_plan_id
              WHERE b.installment_plan_id = OLD.plan_id
                AND (b.installment_sequence = p.n_installments
                     OR EXISTS (SELECT 1 FROM jsonb_array_elements(OLD.lines) x
                                 WHERE (x->>'sequence')::smallint = b.installment_sequence
                                   AND (x->>'interest')::numeric > 0))
    LOOP
      PERFORM write_installment_billing(m.id);
    END LOOP;
  END IF;
  RETURN NULL;
END $$;

-- El «Detalle plan cuotas» del banco: capital + interés = la cuota, o lo que quedó de ella tras un pago
-- dirigido (lo ya pagado es capital)
CREATE OR REPLACE FUNCTION set_installment_detail(p_plan bigint, p_sequence int, p_capital numeric, p_interest numeric)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
  v_cuota   numeric;
  v_prepaid numeric;
  v_move    bigint;
BEGIN
  SELECT principal, prepaid INTO v_cuota, v_prepaid
    FROM account_installment_plan_line WHERE plan_id = p_plan AND sequence = p_sequence;
  IF v_cuota IS NULL THEN
    RAISE EXCEPTION 'No encontramos esa cuota' USING ERRCODE = 'no_data_found';
  END IF;
  IF p_capital IS NULL OR p_capital <= 0 OR p_interest IS NULL OR p_interest < 0 THEN
    RAISE EXCEPTION 'El capital va mayor que cero y el interés, cero o más' USING ERRCODE = 'check_violation';
  END IF;
  IF p_capital + p_interest NOT IN (v_cuota, v_cuota - v_prepaid) THEN
    RAISE EXCEPTION 'Capital % + interés % no es la cuota %', p_capital, p_interest, v_cuota
      USING ERRCODE = 'check_violation';
  END IF;
  UPDATE account_installment_plan_line SET interest = p_interest WHERE plan_id = p_plan AND sequence = p_sequence;
  SELECT id INTO v_move FROM account_move WHERE installment_plan_id = p_plan AND installment_sequence = p_sequence;
  IF v_move IS NOT NULL THEN
    PERFORM write_installment_billing(v_move);
  END IF;
END $$;

-- migrate:down
-- Los que tienen interés o siguen por confirmar no existían antes: se deshacen
DO $$
DECLARE
  u integer;
BEGIN
  FOR u IN SELECT DISTINCT user_id FROM account_installment_prepayment WHERE interest > 0 OR NOT applied LOOP
    PERFORM set_config('app.user_id', u::text, true);
    DELETE FROM account_installment_prepayment WHERE user_id = u AND (interest > 0 OR NOT applied);
  END LOOP;
END $$;
DROP TRIGGER trg_apply_prepayment_on_post ON account_move;
DROP FUNCTION apply_prepayment_on_post();
DROP FUNCTION apply_installment_prepayment(bigint);
CREATE OR REPLACE FUNCTION set_installment_detail(p_plan bigint, p_sequence int, p_capital numeric, p_interest numeric)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
  v_cuota numeric;
  v_move  bigint;
BEGIN
  SELECT principal INTO v_cuota FROM account_installment_plan_line WHERE plan_id = p_plan AND sequence = p_sequence;
  IF v_cuota IS NULL THEN
    RAISE EXCEPTION 'No encontramos esa cuota' USING ERRCODE = 'no_data_found';
  END IF;
  IF p_capital IS NULL OR p_capital <= 0 OR p_interest IS NULL OR p_interest < 0 THEN
    RAISE EXCEPTION 'El capital va mayor que cero y el interés, cero o más' USING ERRCODE = 'check_violation';
  END IF;
  IF p_capital + p_interest <> v_cuota THEN
    RAISE EXCEPTION 'Capital % + interés % no es la cuota %', p_capital, p_interest, v_cuota
      USING ERRCODE = 'check_violation';
  END IF;
  UPDATE account_installment_plan_line SET interest = p_interest WHERE plan_id = p_plan AND sequence = p_sequence;
  SELECT id INTO v_move FROM account_move WHERE installment_plan_id = p_plan AND installment_sequence = p_sequence;
  IF v_move IS NOT NULL THEN
    PERFORM write_installment_billing(v_move);
  END IF;
END $$;

CREATE OR REPLACE FUNCTION undo_installment_prepayment() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM account_installment_plan WHERE id = OLD.plan_id) THEN
    UPDATE account_installment_plan_line pl SET prepaid = pl.prepaid - (x->>'amount')::numeric
      FROM jsonb_array_elements(OLD.lines) x
     WHERE pl.plan_id = OLD.plan_id AND pl.sequence = (x->>'sequence')::smallint;
  ELSE
    DELETE FROM account_move WHERE id = OLD.move_id;
  END IF;
  RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION write_installment_billing(p_move bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
  v_base smallint := (SELECT currency_id FROM res_users WHERE id = current_user_id());
  r      record;
  v_amt  numeric;
  v_int  numeric;
BEGIN
  SELECT pl.plan_id, pl.sequence, pl.principal, pl.interest, p.currency_id, p.expense_account_id,
         p.n_installments, p.move_id, p.card_account_id, installment_plan_rate(p.id) AS rate
    INTO r
    FROM account_move m
    JOIN account_installment_plan_line pl ON pl.plan_id = m.installment_plan_id AND pl.sequence = m.installment_sequence
    JOIN account_installment_plan p ON p.id = pl.plan_id
   WHERE m.id = p_move;
  DELETE FROM account_move_line WHERE move_id = p_move;
  IF r.sequence = r.n_installments THEN
    -- La última: lo que la compra dejó en soles menos lo que se llevaron las anteriores
    SELECT l.credit - coalesce((SELECT sum(round(o.principal * r.rate, 2)) FROM account_installment_plan_line o
                                 WHERE o.plan_id = r.plan_id AND o.sequence < r.sequence), 0)
      INTO v_amt
      FROM account_move_line l
     WHERE l.move_id = r.move_id AND l.account_id = r.card_account_id AND l.credit > 0;
  ELSE
    v_amt := round(r.principal * r.rate, 2);
  END IF;
  v_int := CASE WHEN r.interest > 0 THEN round(r.interest * r.rate, 2) ELSE 0 END;
  INSERT INTO account_move_line (move_id, account_id, name, credit, currency_id, amount_currency)
  VALUES (p_move, system_account('installments'), 'Cuota', v_amt, r.currency_id, -r.principal);
  INSERT INTO account_move_line (move_id, account_id, name, debit, currency_id, amount_currency)
  VALUES (p_move, r.expense_account_id, 'Cuota', v_amt - v_int, v_base, v_amt - v_int);
  IF v_int > 0 THEN
    INSERT INTO account_move_line (move_id, account_id, name, debit, currency_id, amount_currency)
    VALUES (p_move, system_account('interest'), 'Interés', v_int, v_base, v_int);
  END IF;
END $$;

CREATE OR REPLACE FUNCTION check_line_prepaid() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.principal <> OLD.principal AND OLD.prepaid > 0 THEN
    RAISE EXCEPTION 'Esta compra tiene un pago dirigido: deshazlo primero' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

ALTER TABLE account_installment_prepayment
  DROP COLUMN applied,
  DROP COLUMN interest_move_id,
  DROP COLUMN interest;
COMMENT ON COLUMN account_installment_prepayment.lines IS NULL;
