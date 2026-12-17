import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { delay, HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { mockBackend } from "@/test/backend.ts";
import { doc } from "@/test/fixtures.ts";
import { server } from "@/test/server.ts";
import { useDeleteDocument, useDocuments } from "./documents.ts";
import { createQueryClient } from "./query-client.ts";

function setup() {
  const client = createQueryClient({ retryDelay: 0 });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const list = renderHook(() => useDocuments(""), { wrapper });
  const del = renderHook(() => useDeleteDocument(), { wrapper });
  return { list, del };
}
const titles = (r: ReturnType<typeof setup>["list"]) =>
  r.result.current.data?.pages.flatMap((p) => p.items.map((d) => d.title));

describe("useDeleteDocument", () => {
  it("removes the row from the cache before the server has answered", async () => {
    mockBackend({ docs: [doc(1), doc(2)] });
    const { list, del } = setup();
    await waitFor(() => expect(titles(list)).toEqual(["Document 1", "Document 2"]));
    server.use(
      http.delete("*/api/documents/:id", async () => {
        await delay("infinite");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    act(() => del.result.current.mutate(doc(1).id));
    await waitFor(() => expect(titles(list)).toEqual(["Document 2"]));
  });

  it("restores the row from its snapshot when the delete fails", async () => {
    mockBackend({ docs: [doc(1), doc(2)] });
    const { list, del } = setup();
    await waitFor(() => expect(titles(list)).toEqual(["Document 1", "Document 2"]));
    server.use(
      http.delete("*/api/documents/:id", async () => {
        await delay(150);
        return HttpResponse.json({ detail: "no" }, { status: 400 });
      }),
      // The follow-up refetch never answers, so only the rollback can bring the row back.
      http.get("*/api/documents", async () => {
        await delay("infinite");
        return HttpResponse.json({ items: [], next_cursor: null });
      }),
    );
    act(() => del.result.current.mutate(doc(1).id));
    await waitFor(() => expect(titles(list)).toEqual(["Document 2"]));
    await waitFor(() => expect(titles(list)).toEqual(["Document 1", "Document 2"]));
  });
});
