-- migrate:up
-- El saldo anterior que informa el banco y si su subtotal lo arrastra (decisión «Conciliación del total
-- facturado», 29-nov). Desde ahora el BBVA y el Interbank también guardan el saldo anterior que
-- imprimen (bank_previous), pero su subtotal es solo de consumos; el del BCP lo arrastra. Hasta hoy
-- solo el BCP lo guardaba, así que las filas que ya lo tienen son las que lo arrastran.
ALTER TABLE account_credit_card_statement_currency
  ADD COLUMN subtotal_carries boolean NOT NULL DEFAULT false;
UPDATE account_credit_card_statement_currency SET subtotal_carries = true WHERE bank_previous IS NOT NULL;

-- migrate:down
ALTER TABLE account_credit_card_statement_currency DROP COLUMN subtotal_carries;
