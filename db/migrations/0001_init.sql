-- 0001_init.sql
-- Lab 01: the user directory, groups, documents, and the row-level security that guards them.
--
-- Authorization lives HERE, in the database. The API can have a bug and still not leak rows,
-- because Postgres filters every query on the app role. Read docs/adr/0001 for the reasoning.

-- The role the API connects as. It must NOT own the tables and must NOT have BYPASSRLS,
-- otherwise the policies below would not apply to it.
-- Dev-only password: production roles are provisioned by infrastructure code, not migrations.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user') THEN
    CREATE ROLE app_user LOGIN PASSWORD 'app_user'
      NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  END IF;
END
$$;

CREATE TABLE users (
  id   uuid PRIMARY KEY,
  name text NOT NULL UNIQUE
);

CREATE TABLE groups (
  id   uuid PRIMARY KEY,
  name text NOT NULL UNIQUE
);

-- Which user belongs to which group. The composite primary key doubles as the index
-- that the document policy uses: one B-tree probe per (user, group) pair, O(log M).
CREATE TABLE memberships (
  user_id  uuid NOT NULL REFERENCES users (id)  ON DELETE CASCADE,
  group_id uuid NOT NULL REFERENCES groups (id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, group_id)
);

CREATE TABLE documents (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id   uuid NOT NULL REFERENCES users (id),
  group_id   uuid REFERENCES groups (id),            -- NULL means private to the owner
  title      text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  body       text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX documents_owner_idx ON documents (owner_id);
CREATE INDEX documents_group_idx ON documents (group_id) WHERE group_id IS NOT NULL;

-- The identity of the current request. The API sets it with set_config(..., true), which is
-- transaction-local: it disappears at COMMIT or ROLLBACK, so a pooled connection can never
-- carry one user's identity into the next request. Unset means NULL, and NULL matches nothing.
CREATE FUNCTION app_user_id() RETURNS uuid
LANGUAGE sql STABLE
AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

-- Row-level security. FORCE makes the policies apply to the table owner as well
-- (superusers and BYPASSRLS roles always skip them, which is why the API never uses one).
-- Policies call (SELECT app_user_id()) rather than app_user_id(): wrapping the call in a
-- scalar subquery lets the planner evaluate it once per statement instead of once per row.

ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE memberships FORCE ROW LEVEL SECURITY;

CREATE POLICY memberships_select_own ON memberships
  FOR SELECT TO app_user
  USING (user_id = (SELECT app_user_id()));

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;

-- Read: you own it, or it belongs to a group you are a member of.
-- The subquery on memberships is itself filtered by memberships_select_own.
CREATE POLICY documents_select ON documents
  FOR SELECT TO app_user
  USING (
    owner_id = (SELECT app_user_id())
    OR (
      group_id IS NOT NULL
      AND EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.group_id = documents.group_id
          AND m.user_id = (SELECT app_user_id())
      )
    )
  );

-- Create: you can only create documents you own, and only in groups you belong to.
CREATE POLICY documents_insert ON documents
  FOR INSERT TO app_user
  WITH CHECK (
    owner_id = (SELECT app_user_id())
    AND (
      group_id IS NULL
      OR EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.group_id = documents.group_id
          AND m.user_id = (SELECT app_user_id())
      )
    )
  );

-- Change: only the owner, and the result must still satisfy the insert rules.
CREATE POLICY documents_update ON documents
  FOR UPDATE TO app_user
  USING (owner_id = (SELECT app_user_id()))
  WITH CHECK (
    owner_id = (SELECT app_user_id())
    AND (
      group_id IS NULL
      OR EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.group_id = documents.group_id
          AND m.user_id = (SELECT app_user_id())
      )
    )
  );

-- Delete: only the owner.
CREATE POLICY documents_delete ON documents
  FOR DELETE TO app_user
  USING (owner_id = (SELECT app_user_id()));

-- Table privileges are the second lock. RLS filters rows; GRANT decides which operations
-- and columns exist at all. owner_id and id are deliberately not updatable, and the app role
-- has no access to the users table.
GRANT SELECT ON groups TO app_user;
GRANT SELECT ON memberships TO app_user;
GRANT SELECT, INSERT, DELETE ON documents TO app_user;
GRANT UPDATE (title, body, group_id, updated_at) ON documents TO app_user;
