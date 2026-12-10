-- migrate:up
-- El tipo de cambio global guarda 6 decimales, como el de cada movimiento, las cuotas y los estados de
-- cuenta (numeric(12,6)). Con 4, una moneda que vale poco en soles se redondeaba al guardarse: el dong
-- (S/ 0.000136) quedaba en 0.0001, un 27 % menos, y una que no llega a S/ 0.00005 quedaba en cero y
-- la regla «compra mayor que cero» la rechazaba. Los tipos ya cargados no cambian de valor.
ALTER TABLE res_currency_rate
  ALTER COLUMN rate_buy  TYPE numeric(12,6),
  ALTER COLUMN rate_sell TYPE numeric(12,6);

-- migrate:down
-- Volver a 4 decimales redondea los tipos de las monedas chicas: es la pérdida que esta migración evita.
ALTER TABLE res_currency_rate
  ALTER COLUMN rate_buy  TYPE numeric(10,4),
  ALTER COLUMN rate_sell TYPE numeric(10,4);
