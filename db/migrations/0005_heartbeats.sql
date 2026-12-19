-- Lab 06: where the storage consumer keeps heartbeats.
--
-- `event_id` is the ticket number the gateway stamped on the event. Making it the primary key
-- lets the consumer say "insert, and if this ticket is already here do nothing", so a replay
-- (a crash before the Kafka bookmark moved, a re-run of the simulator with the same trace)
-- changes nothing. That is what makes at-least-once delivery safe.

CREATE TABLE heartbeat_events (
  event_id    uuid PRIMARY KEY,
  trace_id    text NOT NULL,
  tenant_id   text NOT NULL,
  tag_id      text NOT NULL,
  gateway_id  text NOT NULL,
  seq         integer NOT NULL CHECK (seq >= 0),
  sent_at     timestamptz NOT NULL,                    -- when the gateway sent it
  received_at timestamptz NOT NULL DEFAULT now()       -- when we stored it
);

-- "The latest heartbeat of each tag" is the question the monitor asks. Newest first keeps that
-- lookup at O(log N) per tag however large the history grows.
CREATE INDEX heartbeat_events_latest_idx ON heartbeat_events (tenant_id, tag_id, sent_at DESC);

-- Events are infrastructure, not user data: the API role gets no privilege (same rule as
-- outbox_events). The consumer connects as the admin role.
REVOKE ALL ON heartbeat_events FROM PUBLIC;
