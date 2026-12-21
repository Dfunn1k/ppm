-- migrate:up
-- Pago dirigido a las cuotas (decisión de Dany, 20-dic-2026, boceto Caso44): como «Dirigir Pago» del
-- BCP, un pago a la tarjeta que se le dice al banco para qué compra en cuotas fue. Solo en compras sin
-- interés, tuyas o prestadas. El cronograma de la compra (cuándo cuenta cada cuota como gasto, o
-- cuándo vence lo que te debe la otra persona) no cambia: cada cuota guarda aparte cuánto ya le
-- pagaste al banco por adelantado (prepaid), y lo que falta facturar resta eso. Es como tachar con
-- lápiz en el cuaderno de letras lo que ya pagaste, sin arrancar ninguna hoja.

ALTER TABLE account_installment_plan_line
  ADD COLUMN prepaid numeric(14,2) NOT NULL DEFAULT 0,
  ADD CONSTRAINT account_installment_plan_line_prepaid_check CHECK (prepaid >= 0 AND prepaid <= principal);

-- Cada pago dirigido: el pago de la tarjeta (una transferencia) y cuánto tachó de cada cuota, para
-- deshacerlo al borrar el pago
CREATE TABLE account_installment_prepayment (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id    integer NOT NULL DEFAULT current_user_id() REFERENCES res_users (id) ON DELETE CASCADE,
  plan_id    bigint NOT NULL,
  move_id    bigint NOT NULL UNIQUE,                 -- el pago de la tarjeta
  mode       text NOT NULL CHECK (mode IN ('next', 'fewer', 'smaller')),
  amount     numeric(14,2) NOT NULL CHECK (amount > 0),
  lines      jsonb NOT NULL,                         -- [{"sequence": 1, "amount": 241.71}, …]
  FOREIGN KEY (plan_id, user_id) REFERENCES account_installment_plan (id, user_id) ON DELETE CASCADE,
  FOREIGN KEY (move_id, user_id) REFERENCES account_move (id, user_id) ON DELETE CASCADE
);
CREATE INDEX ON account_installment_prepayment (plan_id);
SELECT ppm_enable_rls('account_installment_prepayment');

-- Borrar el pago lo deshace: cada cuota vuelve a lo que tenía. Borrar la compra se lleva también sus
-- pagos dirigidos, como «Pagué lo que faltaba» (0029)
CREATE FUNCTION undo_installment_prepayment() RETURNS trigger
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

CREATE TRIGGER trg_undo_installment_prepayment
  AFTER DELETE ON account_installment_prepayment
  FOR EACH ROW EXECUTE FUNCTION undo_installment_prepayment();

-- Un pago dirigido no pasa a por confirmar: las cuotas quedarían tachadas sin que la tarjeta lo vea
CREATE FUNCTION check_prepayment_move_posted() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.state = 'draft' AND OLD.state = 'posted'
     AND EXISTS (SELECT 1 FROM account_installment_prepayment WHERE move_id = OLD.id) THEN
    RAISE EXCEPTION 'Un pago dirigido no pasa a por confirmar: bórralo para deshacerlo'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_prepayment_move_posted
  BEFORE UPDATE OF state ON account_move
  FOR EACH ROW EXECUTE FUNCTION check_prepayment_move_posted();

-- Con un pago dirigido, la compra no se cancela ni cambia de cuota: primero se deshace el pago
CREATE FUNCTION check_plan_prepaid() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.cancel_move_id IS NOT NULL AND OLD.cancel_move_id IS NULL
     AND EXISTS (SELECT 1 FROM account_installment_prepayment WHERE plan_id = NEW.id) THEN
    RAISE EXCEPTION 'Esta compra tiene un pago dirigido: deshazlo primero' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_plan_prepaid
  BEFORE UPDATE OF cancel_move_id ON account_installment_plan
  FOR EACH ROW EXECUTE FUNCTION check_plan_prepaid();

CREATE FUNCTION check_line_prepaid() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.principal <> OLD.principal AND OLD.prepaid > 0 THEN
    RAISE EXCEPTION 'Esta compra tiene un pago dirigido: deshazlo primero' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_line_prepaid
  BEFORE UPDATE OF principal ON account_installment_plan_line
  FOR EACH ROW EXECUTE FUNCTION check_line_prepaid();

-- El estado de la tarjeta: lo que falta facturar ya no cuenta lo pagado por adelantado
CREATE OR REPLACE FUNCTION credit_card_status(p_today date DEFAULT user_today())
RETURNS TABLE (account_id bigint, currency_id smallint, last_closing date, next_closing date,
               date_due date, total_debt numeric, unbilled numeric, to_pay numeric)
LANGUAGE sql STABLE AS $$
  WITH c AS MATERIALIZED (   -- el último corte, una vez por tarjeta y moneda
    SELECT cc.account_id, uc.currency_id, card_last_closing(cc.account_id, p_today) AS last_closing
      FROM account_credit_card cc
      JOIN res_users_currency uc ON uc.user_id = cc.user_id
  )
  SELECT c.account_id, c.currency_id, c.last_closing,
         card_closing_for(c.account_id, c.last_closing + 1),
         cy.date_due,
         coalesce(m.total, 0),
         coalesce(m.charges, 0) + q.installments,
         coalesce(m.total, 0) - coalesce(m.charges, 0) - q.installments
    FROM c
    LEFT JOIN account_credit_card_cycle cy
           ON cy.card_account_id = c.account_id AND cy.closing_date = c.last_closing
   CROSS JOIN LATERAL (
     SELECT -sum(l.amount_currency) AS total,
            -sum(l.amount_currency) FILTER (WHERE l.credit > 0 AND mv.date > c.last_closing
                                              AND p.id IS NULL) AS charges   -- compras sin cuotas tras el corte
       FROM account_move_line l
       JOIN account_move mv ON mv.id = l.move_id AND mv.state = 'posted' AND mv.date <= p_today
       LEFT JOIN account_installment_plan p ON p.move_id = mv.id
      WHERE l.account_id = c.account_id AND l.currency_id = c.currency_id
   ) m
   CROSS JOIN LATERAL (
     SELECT coalesce(sum(pl.principal - pl.prepaid), 0) AS installments   -- lo que el banco aún va a facturar
       FROM account_installment_plan_line pl
       JOIN account_installment_plan p ON p.id = pl.plan_id
       JOIN account_move mv ON mv.id = p.move_id AND mv.state = 'posted' AND mv.date <= p_today
      WHERE p.card_account_id = c.account_id AND p.currency_id = c.currency_id
        AND pl.closing_date > c.last_closing
   ) q
$$;

-- Lo que entra y sale de la plata del presupuesto: qué cuentas cuentan se decide una vez por cuenta,

-- migrate:down
CREATE OR REPLACE FUNCTION credit_card_status(p_today date DEFAULT user_today())
RETURNS TABLE (account_id bigint, currency_id smallint, last_closing date, next_closing date,
               date_due date, total_debt numeric, unbilled numeric, to_pay numeric)
LANGUAGE sql STABLE AS $$
  WITH c AS MATERIALIZED (   -- el último corte, una vez por tarjeta y moneda
    SELECT cc.account_id, uc.currency_id, card_last_closing(cc.account_id, p_today) AS last_closing
      FROM account_credit_card cc
      JOIN res_users_currency uc ON uc.user_id = cc.user_id
  )
  SELECT c.account_id, c.currency_id, c.last_closing,
         card_closing_for(c.account_id, c.last_closing + 1),
         cy.date_due,
         coalesce(m.total, 0),
         coalesce(m.charges, 0) + q.installments,
         coalesce(m.total, 0) - coalesce(m.charges, 0) - q.installments
    FROM c
    LEFT JOIN account_credit_card_cycle cy
           ON cy.card_account_id = c.account_id AND cy.closing_date = c.last_closing
   CROSS JOIN LATERAL (
     SELECT -sum(l.amount_currency) AS total,
            -sum(l.amount_currency) FILTER (WHERE l.credit > 0 AND mv.date > c.last_closing
                                              AND p.id IS NULL) AS charges   -- compras sin cuotas tras el corte
       FROM account_move_line l
       JOIN account_move mv ON mv.id = l.move_id AND mv.state = 'posted' AND mv.date <= p_today
       LEFT JOIN account_installment_plan p ON p.move_id = mv.id
      WHERE l.account_id = c.account_id AND l.currency_id = c.currency_id
   ) m
   CROSS JOIN LATERAL (
     SELECT coalesce(sum(pl.principal), 0) AS installments                -- cuotas de cortes futuros
       FROM account_installment_plan_line pl
       JOIN account_installment_plan p ON p.id = pl.plan_id
       JOIN account_move mv ON mv.id = p.move_id AND mv.state = 'posted' AND mv.date <= p_today
      WHERE p.card_account_id = c.account_id AND p.currency_id = c.currency_id
        AND pl.closing_date > c.last_closing
   ) q
$$;

-- Lo que entra y sale de la plata del presupuesto: qué cuentas cuentan se decide una vez por cuenta,

DROP TRIGGER trg_line_prepaid ON account_installment_plan_line;
DROP FUNCTION check_line_prepaid();
DROP TRIGGER trg_plan_prepaid ON account_installment_plan;
DROP FUNCTION check_plan_prepaid();
DROP TRIGGER trg_prepayment_move_posted ON account_move;
DROP FUNCTION check_prepayment_move_posted();
DROP TRIGGER trg_undo_installment_prepayment ON account_installment_prepayment;
DROP FUNCTION undo_installment_prepayment();
DROP TABLE account_installment_prepayment;
ALTER TABLE account_installment_plan_line DROP COLUMN prepaid;
