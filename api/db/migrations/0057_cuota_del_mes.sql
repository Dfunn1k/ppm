-- migrate:up
-- Pago dirigido y la cuota del mes (pedido de Dany, 31-dic-2026; diseño elegido por Claude con su permiso).
-- El estado de cuenta manda: si el banco cobró una cuota distinta de la que PPM dejó tras un pago dirigido,
-- el pago se reparte de nuevo como lo hizo el banco. El pago y su monto no cambian: cambia qué tacha.

-- Qué se acomodó al importar: «full», el banco cobró entera esa cuota y el pago pasó a las que siguen; si no,
-- la forma en que de verdad lo aplicó
ALTER TABLE account_credit_card_statement_installment
  ADD COLUMN prepaid_as text CHECK (prepaid_as IN ('full', 'next', 'fewer', 'smaller'));

-- Borrar lo tachado con un pago y volver a tachar con otro reparto del mismo monto
CREATE FUNCTION replan_installment_prepayment(p_id bigint, p_lines jsonb, p_mode text) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
  r record;
  x record;
  m record;
BEGIN
  SELECT * INTO r FROM account_installment_prepayment WHERE id = p_id AND applied;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'No encontramos ese pago dirigido' USING ERRCODE = 'no_data_found';
  END IF;
  IF (SELECT (sum((j->>'amount')::numeric), sum((j->>'interest')::numeric)) FROM jsonb_array_elements(p_lines) j)
     IS DISTINCT FROM (r.amount, r.interest) THEN
    RAISE EXCEPTION 'El reparto no suma el pago' USING ERRCODE = 'check_violation';
  END IF;
  PERFORM set_config('ppm.prepay', 'on', true);
  UPDATE account_installment_plan_line pl
     SET prepaid = pl.prepaid - (j->>'amount')::numeric,
         principal = pl.principal + coalesce((j->>'interest')::numeric, 0)
    FROM jsonb_array_elements(r.lines) j
   WHERE pl.plan_id = r.plan_id AND pl.sequence = (j->>'sequence')::smallint;
  FOR x IN SELECT (j->>'sequence')::smallint AS sequence, (j->>'amount')::numeric AS amount,
                  (j->>'interest')::numeric AS interest FROM jsonb_array_elements(p_lines) j
  LOOP
    UPDATE account_installment_plan_line pl
       SET principal = pl.principal - x.interest, prepaid = pl.prepaid + x.amount
     WHERE pl.plan_id = r.plan_id AND pl.sequence = x.sequence
       AND pl.principal - pl.prepaid >= x.amount + x.interest;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'El pago no cabe en esas cuotas' USING ERRCODE = 'check_violation';
    END IF;
  END LOOP;
  PERFORM set_config('ppm.prepay', '', true);
  UPDATE account_installment_prepayment SET lines = p_lines, mode = p_mode WHERE id = p_id;
  -- El gasto de las cuotas ya facturadas cuyo interés cambió
  IF r.interest > 0 THEN
    FOR m IN SELECT b.id FROM account_move b WHERE b.installment_plan_id = r.plan_id LOOP
      PERFORM write_installment_billing(m.id);
    END LOOP;
  END IF;
END $$;

-- El céntimo del redondeo: 1,450.23 en 6 es 241.705, y el banco cobra 241.70 donde PPM puso 241.71. Esa cuota
-- y las que faltan iguales toman la del banco; la última cierra, y el total no cambia
CREATE FUNCTION adopt_installment_cent(p_plan bigint, p_sequence int, p_principal numeric) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
  v_old   numeric;
  v_n     int;
  v_diff  numeric;
BEGIN
  SELECT pl.principal, p.n_installments INTO v_old, v_n
    FROM account_installment_plan_line pl JOIN account_installment_plan p ON p.id = pl.plan_id
   WHERE pl.plan_id = p_plan AND pl.sequence = p_sequence;
  IF v_old IS NULL OR p_sequence >= v_n OR abs(p_principal - v_old) > 0.01 THEN
    RAISE EXCEPTION 'Esa cuota no se ajusta por el redondeo' USING ERRCODE = 'check_violation';
  END IF;
  PERFORM set_config('ppm.prepay', 'on', true);
  WITH changed AS (
    UPDATE account_installment_plan_line pl SET principal = p_principal
     WHERE pl.plan_id = p_plan
       AND (pl.sequence = p_sequence
            OR (pl.sequence > p_sequence AND pl.sequence < v_n AND pl.principal = v_old AND pl.prepaid = 0
                AND pl.interest IS NULL
                AND NOT EXISTS (SELECT 1 FROM account_move b WHERE b.installment_plan_id = pl.plan_id
                                                               AND b.installment_sequence = pl.sequence)))
    RETURNING 1)
  SELECT count(*) * (v_old - p_principal) INTO v_diff FROM changed;
  UPDATE account_installment_plan_line SET principal = principal + v_diff
   WHERE plan_id = p_plan AND sequence = v_n;
  PERFORM set_config('ppm.prepay', '', true);
END $$;

-- migrate:down
DROP FUNCTION adopt_installment_cent(bigint, int, numeric);
DROP FUNCTION replan_installment_prepayment(bigint, jsonb, text);
ALTER TABLE account_credit_card_statement_installment DROP COLUMN prepaid_as;
