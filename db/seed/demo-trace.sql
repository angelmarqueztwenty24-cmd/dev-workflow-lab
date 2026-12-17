-- db/seed/demo-trace.sql
-- One demo trace for the Activity page: six events from run start to deploy, recorded by
-- alice (the agent run) and bob (the reviewer). Dev data only, fixed ids, safe to re-run.
-- Load it AFTER the users matrix: `just seed-demo` does both.
--
-- Rows are inserted as the admin role, so the "actor is the caller" rule of the API does not
-- apply here; that rule is about requests, and this is a seed.

DELETE FROM provenance_events WHERE trace_id = 'trc_demo_one';

INSERT INTO provenance_events (id, trace_id, task_id, kind, actor_id, base_sha, head_sha, payload, occurred_at) VALUES
  ('e0000000-0000-4000-8000-000000000001', 'trc_demo_one', 'ENG-482', 'run_started',
   'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', NULL, NULL, '{"agent": "demo-agent"}', '2026-12-14 09:00:00+00'),
  ('e0000000-0000-4000-8000-000000000002', 'trc_demo_one', 'ENG-482', 'commit',
   'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', '1111111111111111111111111111111111111111',
   '3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7', '{"message": "add search box"}', '2026-12-14 09:20:00+00'),
  ('e0000000-0000-4000-8000-000000000003', 'trc_demo_one', 'ENG-482', 'pr_opened',
   'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', '1111111111111111111111111111111111111111',
   '3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7', '{"pr": 42}', '2026-12-14 09:25:00+00'),
  ('e0000000-0000-4000-8000-000000000004', 'trc_demo_one', 'ENG-482', 'review_approved',
   'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', NULL,
   '3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7', '{"pr": 42}', '2026-12-14 10:05:00+00'),
  ('e0000000-0000-4000-8000-000000000005', 'trc_demo_one', 'ENG-482', 'ci_passed',
   'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', NULL,
   '3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7', '{"checks": 6}', '2026-12-14 10:12:00+00'),
  ('e0000000-0000-4000-8000-000000000006', 'trc_demo_one', 'ENG-482', 'deployed',
   'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', NULL,
   '3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7', '{"env": "dev"}', '2026-12-14 10:30:00+00');
