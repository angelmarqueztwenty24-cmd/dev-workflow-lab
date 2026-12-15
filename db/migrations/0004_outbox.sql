-- Lab 03: the transactional outbox (ADR 0005).
--
-- Every change to a document writes an event row in the SAME transaction. Commit keeps both,
-- rollback discards both, so "the change happened" and "the event exists" can never disagree.
-- A separate worker reads the events later and feeds the warehouse (packages/warehouse).

CREATE TABLE outbox_events (
  -- Delivery order within the worker's claim. NOT a commit order: see ADR 0005, "ordering trap".
  id           bigserial PRIMARY KEY,
  event_type   text NOT NULL
               CHECK (event_type IN ('document.created', 'document.updated', 'document.deleted')),
  aggregate_id uuid NOT NULL,                -- the document the event is about
  payload      jsonb NOT NULL CHECK (octet_length(payload::text) <= 4096),
  occurred_at  timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz                   -- NULL until the worker has delivered it
);

-- The worker's query only ever looks at unpublished rows. A partial index keeps that lookup
-- small (O(log U) for U unpublished rows) however large the published history grows.
CREATE INDEX outbox_unpublished_idx ON outbox_events (id) WHERE published_at IS NULL;

-- Events are infrastructure, not user data. The API role gets no privilege here at all.
-- (Tables are open to PUBLIC only if someone grants it; we never do.)
REVOKE ALL ON outbox_events FROM PUBLIC;

-- Runs with the privileges of the function owner (the migration role), so app_user can cause
-- an event without being able to read or forge one. The fixed search_path is required for any
-- SECURITY DEFINER function: without it, a caller could shadow names and run their own code
-- with the owner's privileges.
-- The payload holds ids, timestamps and sizes. Never the title or body: data that is not in
-- the event cannot leak from the warehouse.
CREATE FUNCTION documents_to_outbox() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  d documents;
BEGIN
  IF TG_OP = 'DELETE' THEN
    d := OLD;
  ELSE
    d := NEW;
  END IF;

  INSERT INTO public.outbox_events (event_type, aggregate_id, payload)
  VALUES (
    CASE TG_OP
      WHEN 'INSERT' THEN 'document.created'
      WHEN 'UPDATE' THEN 'document.updated'
      ELSE 'document.deleted'
    END,
    d.id,
    jsonb_build_object(
      'document_id',  d.id,
      'owner_id',     d.owner_id,
      'group_id',     d.group_id,
      'title_length', length(d.title),
      'body_length',  length(d.body),
      'created_at',   d.created_at,
      'updated_at',   d.updated_at,
      'actor_id',     public.app_user_id()
    )
  );
  RETURN NULL;  -- AFTER trigger: the return value is ignored
END
$$;

REVOKE ALL ON FUNCTION documents_to_outbox() FROM PUBLIC;

-- One event per changed row, after the change succeeded (so a failed constraint emits nothing).
CREATE TRIGGER documents_outbox
  AFTER INSERT OR UPDATE OR DELETE ON documents
  FOR EACH ROW EXECUTE FUNCTION documents_to_outbox();
