-- Lab 06 step 10: one column that is both a lease and a retry timer.
--
-- A worker CLAIMS a delivery by moving `next_attempt_at` into the future (the lease). While the
-- lease runs, no other worker can claim the row. If the worker dies mid-send the lease runs
-- out and the row becomes claimable again. A failed send sets the same column to "now plus a
-- growing wait" (the retry timer). A delivery is due when status = 'pending' AND
-- next_attempt_at <= now().
--
-- The send happens OUTSIDE any database transaction: a slow provider must not hold a row lock
-- or a connection. The price is that a crash between "provider accepted it" and "row marked
-- sent" sends twice, which is why the provider call carries the key alarm_id:channel.

ALTER TABLE alarm_deliveries ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT now();

DROP INDEX alarm_deliveries_pending_idx;
CREATE INDEX alarm_deliveries_due_idx ON alarm_deliveries (channel, next_attempt_at)
  WHERE status = 'pending';
