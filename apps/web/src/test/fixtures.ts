import type { components } from "@lab/contracts";

export type Doc = components["schemas"]["Document"];
export type Me = components["schemas"]["Me"];
export type ProvenanceEvent = components["schemas"]["ProvenanceEvent"];

export const ENG = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee";
export const SALES = "55555555-5555-4555-8555-555555555555";
export const ALICE = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
export const BOB = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

export const alice: Me = {
  user_id: ALICE,
  groups: [
    { id: ENG, name: "eng" },
    { id: SALES, name: "sales" },
  ],
};

export function doc(n: number, overrides: Partial<Doc> = {}): Doc {
  return {
    id: `d0c00000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    owner_id: ALICE,
    group_id: null,
    title: `Document ${n}`,
    body: `Body of document ${n}.`,
    created_at: "2026-12-14T10:00:00Z",
    updated_at: "2026-12-14T10:00:00Z",
    ...overrides,
  };
}

export function event(n: number, overrides: Partial<ProvenanceEvent> = {}): ProvenanceEvent {
  return {
    id: `e0000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    trace_id: "trc_demo_one",
    task_id: "task-1",
    kind: "task.started",
    actor_id: ALICE,
    base_sha: null,
    head_sha: null,
    payload: {},
    occurred_at: `2026-12-14T10:0${n}:00Z`,
    ...overrides,
  };
}
