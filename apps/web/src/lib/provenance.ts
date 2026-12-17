import type { components } from "@lab/contracts";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./api.ts";

export type ProvenanceEvent = components["schemas"]["ProvenanceEvent"];

/** Same rule the API enforces, so a typo never costs a round trip. */
export const TRACE_ID = /^trc_[a-z0-9_]{4,60}$/;

export function useProvenance(traceId: string | undefined) {
  return useQuery({
    queryKey: ["provenance", traceId],
    enabled: Boolean(traceId && TRACE_ID.test(traceId)),
    queryFn: async (): Promise<ProvenanceEvent[]> =>
      unwrap(await api.GET("/provenance", { params: { query: { trace_id: traceId as string } } })),
  });
}
