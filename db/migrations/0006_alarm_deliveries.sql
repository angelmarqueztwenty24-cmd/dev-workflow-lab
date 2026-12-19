-- Lab 06: who still needs to be told about which alarm.
--
-- One row per (alarm, channel). The primary key makes "write the list again" a no-op, so a
-- replayed alarm can never create a second text message. This is the outbox idea from Lab 03
-- applied to notifications: the consumer only WRITES rows, and a worker (step 10) later claims
-- pending rows and does the slow, unreliable part (calling the SMS or email provider).
--
-- The alarm's text is copied into the row so a worker needs no second lookup.

CREATE TABLE alarm_deliveries (
  alarm_id    uuid NOT NULL,
  channel     text NOT NULL CHECK (channel IN ('sms', 'email', 'push')),
  tenant_id   text NOT NULL,
  tag_id      text NOT NULL,
  severity    text NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
  message     text NOT NULL,
  trace_id    text NOT NULL,
  raised_at   timestamptz NOT NULL,
  status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
  attempts    integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  last_error  text,
  created_at  timestamptz NOT NULL DEFAULT now(),
  sent_at     timestamptz,
  PRIMARY KEY (alarm_id, channel)
);

-- A worker only ever asks for pending rows of its own channel, oldest first. A partial index
-- keeps that lookup small however many delivered rows pile up.
CREATE INDEX alarm_deliveries_pending_idx ON alarm_deliveries (channel, created_at)
  WHERE status = 'pending';

-- Infrastructure, not user data: the API role gets no privilege.
REVOKE ALL ON alarm_deliveries FROM PUBLIC;
