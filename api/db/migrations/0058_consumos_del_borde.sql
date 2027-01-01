-- migrate:up
-- Los consumos del borde (pedido de Dany, 31-dic-2026; opción A, elegida por Dany): el banco agrupa por la fecha
-- en que procesa, no por la de la compra. Una compra de los últimos días del ciclo que no salió en el estado de
-- cuenta sale en el siguiente. Su fecha no cambia: `card_date` dice desde cuándo cuenta en la tarjeta. Como la
-- carta que llega después del último recojo: la fecha de la carta es la misma, sale con el siguiente.
ALTER TABLE account_move
  ADD COLUMN card_date date,
  ADD CONSTRAINT card_date_after CHECK (card_date > date);
COMMENT ON COLUMN account_move.card_date IS
  'El primer día del ciclo de la tarjeta en que el banco la cobra, si no es el de su fecha; null = el de su fecha';

-- Con otra fecha vuelve a mandar la fecha
CREATE FUNCTION clear_card_date() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.date <> OLD.date AND NEW.card_date IS NOT DISTINCT FROM OLD.card_date THEN
    NEW.card_date := NULL;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_clear_card_date BEFORE UPDATE OF date ON account_move
  FOR EACH ROW WHEN (OLD.card_date IS NOT NULL) EXECUTE FUNCTION clear_card_date();

CREATE OR REPLACE FUNCTION credit_card_status(p_today date DEFAULT user_today())
 RETURNS TABLE(account_id bigint, currency_id smallint, last_closing date, next_closing date, date_due date, total_debt numeric, unbilled numeric, to_pay numeric)
 LANGUAGE sql
 STABLE
AS $$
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
            -sum(l.amount_currency) FILTER (WHERE l.credit > 0 AND coalesce(mv.card_date, mv.date) > c.last_closing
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

CREATE OR REPLACE FUNCTION realign_card_closings(p_card bigint)
 RETURNS void
 LANGUAGE plpgsql
AS $$
DECLARE
  r       record;
  v_close date;
  v_lock  date := coalesce((SELECT lock_date FROM res_users WHERE id = current_user_id()), '-infinity');
BEGIN
  FOR r IN
    SELECT pl.id, pl.n_installments, coalesce(m.card_date, m.date)
           + CASE WHEN EXISTS (SELECT 1 FROM account_move_line o
                                WHERE o.move_id = m.id AND o.account_id = system_account('opening'))
                  THEN 1 ELSE 0 END AS anchor,
           (SELECT count(*) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
             WHERE l.move_id = m.id AND a.partner_required) = pl.n_installments AS parts
      FROM account_installment_plan pl
      JOIN account_move m ON m.id = pl.move_id
     WHERE pl.card_account_id = p_card
  LOOP
    v_close := card_closing_for(p_card, r.anchor);
    FOR k IN 1..r.n_installments LOOP
      UPDATE account_installment_plan_line SET closing_date = v_close
       WHERE plan_id = r.id AND sequence = k AND closing_date <> v_close;
      v_close := card_closing_for(p_card, v_close + 1);
    END LOOP;
    IF r.parts THEN
      PERFORM set_plan_maturities(r.id);
    END IF;
  END LOOP;
  UPDATE account_move m SET date = pl.closing_date
    FROM account_installment_plan_line pl
    JOIN account_installment_plan p ON p.id = pl.plan_id
   WHERE p.card_account_id = p_card
     AND m.installment_plan_id = pl.plan_id AND m.installment_sequence = pl.sequence
     AND m.date <> pl.closing_date
     AND m.date > v_lock AND pl.closing_date > v_lock;
END $$;

-- migrate:down
CREATE OR REPLACE FUNCTION credit_card_status(p_today date DEFAULT user_today())
 RETURNS TABLE(account_id bigint, currency_id smallint, last_closing date, next_closing date, date_due date, total_debt numeric, unbilled numeric, to_pay numeric)
 LANGUAGE sql
 STABLE
AS $$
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

CREATE OR REPLACE FUNCTION realign_card_closings(p_card bigint)
 RETURNS void
 LANGUAGE plpgsql
AS $$
DECLARE
  r       record;
  v_close date;
  v_lock  date := coalesce((SELECT lock_date FROM res_users WHERE id = current_user_id()), '-infinity');
BEGIN
  FOR r IN
    SELECT pl.id, pl.n_installments, m.date
           + CASE WHEN EXISTS (SELECT 1 FROM account_move_line o
                                WHERE o.move_id = m.id AND o.account_id = system_account('opening'))
                  THEN 1 ELSE 0 END AS anchor,
           (SELECT count(*) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
             WHERE l.move_id = m.id AND a.partner_required) = pl.n_installments AS parts
      FROM account_installment_plan pl
      JOIN account_move m ON m.id = pl.move_id
     WHERE pl.card_account_id = p_card
  LOOP
    v_close := card_closing_for(p_card, r.anchor);
    FOR k IN 1..r.n_installments LOOP
      UPDATE account_installment_plan_line SET closing_date = v_close
       WHERE plan_id = r.id AND sequence = k AND closing_date <> v_close;
      v_close := card_closing_for(p_card, v_close + 1);
    END LOOP;
    IF r.parts THEN
      PERFORM set_plan_maturities(r.id);
    END IF;
  END LOOP;
  UPDATE account_move m SET date = pl.closing_date
    FROM account_installment_plan_line pl
    JOIN account_installment_plan p ON p.id = pl.plan_id
   WHERE p.card_account_id = p_card
     AND m.installment_plan_id = pl.plan_id AND m.installment_sequence = pl.sequence
     AND m.date <> pl.closing_date
     AND m.date > v_lock AND pl.closing_date > v_lock;
END $$;

DROP TRIGGER trg_clear_card_date ON account_move;
DROP FUNCTION clear_card_date();
ALTER TABLE account_move DROP COLUMN card_date;
