-- Lab 01, exercise 5: a read-only "viewer" role inside a group.
-- A migration that has been applied is history: never edit 0001, add 0002.

ALTER TABLE memberships
  ADD COLUMN role text NOT NULL DEFAULT 'member' CHECK (role IN ('member', 'viewer'));

-- Viewers can read what the group shares (documents_select only asks "are you a member?"),
-- but writing into a group now requires role = 'member'. Policies cannot be edited in place,
-- so each one is dropped and recreated.

DROP POLICY documents_insert ON documents;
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
          AND m.role = 'member'
      )
    )
  );

DROP POLICY documents_update ON documents;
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
          AND m.role = 'member'
      )
    )
  );
