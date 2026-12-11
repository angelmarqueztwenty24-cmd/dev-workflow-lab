-- db/seed/matrix.sql
-- The users matrix: four users, two groups, five documents. Small on purpose, so every
-- allow/deny decision can be worked out by hand. The Gherkin examples in
-- packages/cli/tests/features/ are the expected outcomes for this data.
--
--   user   groups        owns
--   alice  eng, sales    Eng roadmap (eng), Alice draft (private)
--   bob    eng           Eng retro (eng), Bob notes (private)
--   carol  sales         Sales plan (sales)
--   dave   -             nothing
--   erin   eng (viewer)  nothing; can read eng documents but cannot write to eng
--
-- Fixed UUIDs keep tests and docs readable. Run with: just seed

INSERT INTO users (id, name) VALUES
  ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'alice'),
  ('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'bob'),
  ('cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'carol'),
  ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'dave'),
  ('11111111-1111-4111-8111-111111111111', 'erin');

INSERT INTO groups (id, name) VALUES
  ('eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'eng'),
  ('55555555-5555-4555-8555-555555555555', 'sales');

INSERT INTO memberships (user_id, group_id) VALUES
  ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee'),
  ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', '55555555-5555-4555-8555-555555555555'),
  ('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee'),
  ('cccccccc-cccc-4ccc-8ccc-cccccccccccc', '55555555-5555-4555-8555-555555555555');

INSERT INTO memberships (user_id, group_id, role) VALUES
  ('11111111-1111-4111-8111-111111111111', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'viewer');

INSERT INTO documents (id, owner_id, group_id, title, body) VALUES
  ('d0c00000-0000-4000-8000-000000000001', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
   'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'Eng roadmap', 'Q1 plan for engineering.'),
  ('d0c00000-0000-4000-8000-000000000002', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
   '55555555-5555-4555-8555-555555555555', 'Sales plan', 'Pipeline targets.'),
  ('d0c00000-0000-4000-8000-000000000003', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
   NULL, 'Bob notes', 'Private scratch notes.'),
  ('d0c00000-0000-4000-8000-000000000004', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
   'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'Eng retro', 'What went well.'),
  ('d0c00000-0000-4000-8000-000000000005', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
   NULL, 'Alice draft', 'Unshared draft.');
