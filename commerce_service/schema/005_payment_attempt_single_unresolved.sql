-- A payment order may have at most one attempt whose provider outcome is
-- unresolved. A timeout is not a terminal failure: only a provider-confirmed
-- failure or a known-not-configured adapter releases this slot.
DO $$
BEGIN
  IF EXISTS (
    SELECT order_id
      FROM payment_attempts
     WHERE status IN ('initiated','pending','verified')
        OR (
          status='failed'
          AND COALESCE(failure_code,'') NOT IN
              ('PaymentNotConfigured','ProviderConfirmedFailure')
        )
     GROUP BY order_id
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION
      'payment migration blocked: multiple unresolved provider attempts exist for one order';
  END IF;
END;
$$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_commerce_one_unresolved_payment_attempt
  ON payment_attempts(order_id)
  WHERE status IN ('initiated','pending','verified')
     OR (
       status='failed'
       AND COALESCE(failure_code,'') NOT IN
           ('PaymentNotConfigured','ProviderConfirmedFailure')
     );
