-- Lab 01.5: an append-only log of who or what changed what, tied together by a trace id.
--
-- Append-only is enforced by privileges, not by trust: app_user is granted SELECT and INSERT
-- and nothing else, so UPDATE and DELETE fail with "permission denied" whatever the API does.
-- (The table owner and superusers can still change rows. Production would also ship the log
-- to storage nobody here can write to.)

CREATE TABLE provenance_events (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  -- One id follows a piece of work across commits, reviews and deploys.
  trace_id    text NOT NULL CHECK (trace_id ~ '^trc_[a-z0-9_]{4,60}$'),
  task_id     text CHECK (task_id IS NULL OR length(task_id) BETWEEN 1 AND 100),
  kind        text NOT NULL
              CHECK (kind IN ('run_started', 'commit', 'pr_opened',
                              'review_approved', 'ci_passed', 'deployed')),
  -- Who recorded the event. Descriptive git metadata (author, committer) goes in payload:
  -- it is claimed, not proven, so it must never be the identity we trust.
  actor_id    uuid NOT NULL REFERENCES users (id),
  base_sha    text CHECK (base_sha IS NULL OR base_sha ~ '^[0-9a-f]{40}$'),
  head_sha    text CHECK (head_sha IS NULL OR head_sha ~ '^[0-9a-f]{40}$'),
  payload     jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (octet_length(payload::text) <= 8192),
  occurred_at timestamptz NOT NULL DEFAULT now()
);

-- The timeline query: all events of one trace, in order.
CREATE INDEX provenance_trace_idx ON provenance_events (trace_id, occurred_at, id);
-- "Which trace produced this commit?"
CREATE INDEX provenance_head_sha_idx ON provenance_events (head_sha) WHERE head_sha IS NOT NULL;

ALTER TABLE provenance_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE provenance_events FORCE ROW LEVEL SECURITY;

-- Any signed-in user can read the whole log (an audit log is only useful if it is open).
-- No identity means no rows, the same fail-closed rule as the other tables.
CREATE POLICY provenance_select ON provenance_events
  FOR SELECT TO app_user
  USING ((SELECT app_user_id()) IS NOT NULL);

-- You can only add events as yourself. There is no UPDATE or DELETE policy, and no grant.
CREATE POLICY provenance_insert ON provenance_events
  FOR INSERT TO app_user
  WITH CHECK (actor_id = (SELECT app_user_id()));

GRANT SELECT, INSERT ON provenance_events TO app_user;
