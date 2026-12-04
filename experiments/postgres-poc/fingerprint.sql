-- A deterministic comparison of the actual synthetic rows, not only counts.
SELECT md5(string_agg(item,'|' ORDER BY item)) FROM (
 SELECT 'movement:'||to_jsonb(t)::text AS item FROM poc.movement t UNION ALL
 SELECT 'request:'||to_jsonb(t)::text FROM poc.request t UNION ALL
 SELECT 'settlement:'||to_jsonb(t)::text FROM poc.settlement t UNION ALL
 SELECT 'audit:'||to_jsonb(t)::text FROM poc.audit t
) x;
