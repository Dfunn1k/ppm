-- migrate:up
-- Las cuotas de antes de PPM con su número real (decisión «Cuotas de antes de PPM con su número real»,
-- 30-nov, opción A). El plan sigue numerado de 1 a n por dentro (cancelar, la última cuota, los asientos
-- de cada cuota no cambian) y recuerda cuántas cuotas de la compra se facturaron antes de PPM: la que
-- se muestra y la que se busca en el estado de cuenta es la de adentro más ese desfase. Como una libreta
-- nueva que dice en la tapa «sigue de la anterior, que tenía 2 páginas».
ALTER TABLE account_installment_plan
  ADD COLUMN prior_installments smallint NOT NULL DEFAULT 0 CHECK (prior_installments >= 0),
  ADD CONSTRAINT plan_total_installments CHECK (n_installments + prior_installments <= 60);

-- Cuotas de antes de PPM sabiendo de cuántas era la compra: «faltan 1 de 3». La de siempre (sin p_of)
-- sigue igual: era de tantas como faltan
CREATE FUNCTION post_card_installments_opening(p_card bigint, p_currency_id smallint, p_each numeric,
                                               p_n int, p_ref text, p_rate numeric, p_today date, p_of int)
RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE
  v_move bigint;
BEGIN
  IF p_of IS NOT NULL AND (p_of < coalesce(p_n, 0) OR p_of > 60) THEN
    RAISE EXCEPTION 'La compra era de tantas cuotas como faltan o más, hasta 60' USING ERRCODE = 'check_violation';
  END IF;
  v_move := post_card_installments_opening(p_card, p_currency_id, p_each, p_n, p_ref, p_rate, p_today);
  UPDATE account_installment_plan SET prior_installments = coalesce(p_of, p_n) - p_n WHERE move_id = v_move;
  RETURN v_move;
END $$;

-- migrate:down
DROP FUNCTION post_card_installments_opening(bigint, smallint, numeric, int, text, numeric, date, int);
ALTER TABLE account_installment_plan DROP CONSTRAINT plan_total_installments, DROP COLUMN prior_installments;
