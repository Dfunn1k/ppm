-- migrate:up
-- Orden del backend, fase 5 (13-dic-2026): dos funciones calculaban lo mismo una vez por apunte en vez de
-- una vez por cuenta. Dan el mismo resultado; solo dejan de repetir el cálculo.

-- El estado de cada tarjeta: el último corte se calcula una vez por tarjeta y moneda (MATERIALIZED),
-- no una vez por cada compra al sumar lo que entró después del corte.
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
-- no una vez por apunte.
CREATE OR REPLACE FUNCTION money_flows(p_to date)
RETURNS TABLE (date date, move_id bigint, amount numeric)
LANGUAGE sql STABLE AS $$
  WITH k AS MATERIALIZED (SELECT a.id FROM account_account a WHERE budget_default_in(a.id))
  SELECT m.date, m.id, sum(l.balance)
    FROM account_move m
    JOIN account_move_line l ON l.move_id = m.id
    JOIN k ON k.id = l.account_id
   WHERE m.state = 'posted' AND m.date <= p_to
   GROUP BY m.date, m.id
  HAVING sum(l.balance) <> 0
$$;

-- migrate:down
CREATE OR REPLACE FUNCTION credit_card_status(p_today date DEFAULT user_today())
RETURNS TABLE (account_id bigint, currency_id smallint, last_closing date, next_closing date,
               date_due date, total_debt numeric, unbilled numeric, to_pay numeric)
LANGUAGE sql STABLE AS $$
  WITH c AS (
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

CREATE OR REPLACE FUNCTION money_flows(p_to date)
RETURNS TABLE (date date, move_id bigint, amount numeric)
LANGUAGE sql STABLE AS $$
  SELECT m.date, m.id, sum(l.balance)
    FROM account_move m
    JOIN account_move_line l ON l.move_id = m.id
   WHERE m.state = 'posted' AND m.date <= p_to AND budget_default_in(l.account_id)
   GROUP BY m.date, m.id
  HAVING sum(l.balance) <> 0
$$;
