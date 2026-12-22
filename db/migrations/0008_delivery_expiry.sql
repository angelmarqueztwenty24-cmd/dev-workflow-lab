-- Lab 06 follow-up: deliveries can expire.
--
-- A delivery that is still pending after `max_age` (set on the notifier, default 15 minutes) is
-- marked 'expired' instead of being sent late. An SMS about a problem from three hours ago is
-- noise at best. During a long provider outage this replaces "give up after N attempts", which
-- burned rows in minutes and needed an operator to requeue them.
--
-- 'expired' is a visible end state, like 'failed': the row stays, with the reason in last_error.

ALTER TABLE alarm_deliveries DROP CONSTRAINT alarm_deliveries_status_check;
ALTER TABLE alarm_deliveries ADD CONSTRAINT alarm_deliveries_status_check
  CHECK (status IN ('pending', 'sent', 'failed', 'expired'));
