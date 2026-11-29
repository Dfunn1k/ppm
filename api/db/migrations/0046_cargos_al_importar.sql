-- migrate:up
-- Los cargos del banco del estado de cuenta (desgravamen, membresía, comisiones) se registran solos al
-- importarlo (decisión «Cargos del banco al importar el estado de cuenta», 29-nov): cada uno queda con
-- su movimiento en PPM y qué se hizo, para contarlo en «De dónde sale» y preguntar si ya había otro monto.
--   confirmed: estaba por confirmar y se confirmó con el monto del banco
--   created:   no había ninguno y se registró en la fecha de corte
--   existing:  ya estaba registrado con ese monto
--   differs:   ya había uno con otro monto: se pregunta
--   kept:      «Dejarlo así»
--   locked:    cae en un periodo cerrado y no se pudo registrar
ALTER TABLE account_credit_card_statement_line
  ADD COLUMN move_id bigint REFERENCES account_move (id) ON DELETE SET NULL,
  ADD COLUMN settled text CHECK (settled IN ('confirmed', 'created', 'existing', 'differs', 'kept', 'locked'));

-- migrate:down
ALTER TABLE account_credit_card_statement_line DROP COLUMN settled, DROP COLUMN move_id;
