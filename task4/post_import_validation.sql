
SELECT
  COUNT(*) AS phase2_table_count,
  COUNT(*) FILTER (
    WHERE EXISTS (
      SELECT 1
      FROM pg_constraint con
      WHERE con.conrelid = to_regclass(format('%I.%I', t.schemaname, t.tablename))
        AND con.contype = 'p'
        AND con.convalidated
    )
  ) AS tables_with_validated_primary_key,
  COUNT(*) FILTER (
    WHERE NOT EXISTS (
      SELECT 1
      FROM pg_constraint con
      WHERE con.conrelid = to_regclass(format('%I.%I', t.schemaname, t.tablename))
        AND con.contype = 'p'
        AND con.convalidated
    )
  ) AS tables_missing_validated_primary_key
FROM pg_tables t
WHERE t.schemaname = 'phase2';


SELECT
  con.contype AS constraint_type,
  COUNT(*) AS constraint_count,
  COUNT(*) FILTER (WHERE con.convalidated) AS validated_count,
  COUNT(*) FILTER (WHERE NOT con.convalidated) AS not_validated_count
FROM pg_constraint con
JOIN pg_class rel ON rel.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = rel.relnamespace
WHERE ns.nspname = 'phase2'
  AND con.contype IN ('p', 'f', 'c')
GROUP BY con.contype
ORDER BY con.contype;

SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'phase2'
  AND is_nullable = 'NO'
ORDER BY table_name, ordinal_position;

SELECT 'diagnostic_order.priority' AS domain_name, priority AS value, COUNT(*) AS row_count
FROM phase2.diagnostic_order
GROUP BY priority
UNION ALL
SELECT 'diagnostic_order.order_status', order_status, COUNT(*)
FROM phase2.diagnostic_order
GROUP BY order_status
UNION ALL
SELECT 'diagnostic_examination.examination_status', examination_status, COUNT(*)
FROM phase2.diagnostic_examination
GROUP BY examination_status
UNION ALL
SELECT 'discharge_record.discharge_destination', discharge_destination, COUNT(*)
FROM phase2.discharge_record
GROUP BY discharge_destination
ORDER BY domain_name, value;
