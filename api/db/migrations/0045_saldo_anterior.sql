-- migrate:up
-- Lo que debías del estado anterior, como lo imprime el banco (decisión «Conciliación con la deuda
-- anterior», 29-nov). El SUB TOTAL del BCP arrastra el total facturado del estado anterior y resta los
-- pagos del ciclo: para compararlo, PPM necesita ese «SALDO ANTERIOR». Los lectores que no lo traen
-- (BBVA, Interbank: su subtotal es solo de consumos) lo dejan vacío.
ALTER TABLE account_credit_card_statement_currency ADD COLUMN bank_previous numeric(14,2);

-- migrate:down
ALTER TABLE account_credit_card_statement_currency DROP COLUMN bank_previous;
