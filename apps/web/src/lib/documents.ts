import type { components } from "@lab/contracts";
import {
  type InfiniteData,
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { toast } from "sonner";
import { api, unwrap } from "./api.ts";

export type Doc = components["schemas"]["Document"];
export type DocumentCreate = components["schemas"]["DocumentCreate"];
export type DocumentUpdate = components["schemas"]["DocumentUpdate"];
type Page = { items: Doc[]; next_cursor?: string | null };

export const documentsKey = (q: string) => ["documents", { q }] as const;
const ALL = ["documents"] as const;

/** Cursor-paged list; `q` is part of the key so each search has its own cache. */
export function useDocuments(q: string) {
  return useInfiniteQuery({
    queryKey: documentsKey(q),
    placeholderData: keepPreviousData,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }): Promise<Page> =>
      unwrap(
        await api.GET("/documents", {
          params: {
            query: { limit: 50, ...(q ? { q } : {}), ...(pageParam ? { after: pageParam } : {}) },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useCreateDocument() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (input: DocumentCreate) =>
      unwrap(await api.POST("/documents", { body: input })),
    onSuccess: () => {
      toast.success("Document created");
      return client.invalidateQueries({ queryKey: ALL });
    },
  });
}

export function useUpdateDocument() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, ...body }: DocumentUpdate & { id: string }) =>
      unwrap(
        await api.PATCH("/documents/{document_id}", {
          params: { path: { document_id: id } },
          body,
        }),
      ),
    onSuccess: () => {
      toast.success("Document updated");
      return client.invalidateQueries({ queryKey: ALL });
    },
  });
}

/** Removes the row immediately; puts every cached list back if the server says no. */
export function useDeleteDocument() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) =>
      unwrap(
        await api.DELETE("/documents/{document_id}", { params: { path: { document_id: id } } }),
      ),
    onMutate: async (id) => {
      await client.cancelQueries({ queryKey: ALL });
      const snapshot = client.getQueriesData<InfiniteData<Page>>({ queryKey: ALL });
      client.setQueriesData<InfiniteData<Page>>(
        { queryKey: ALL },
        (data) =>
          data && {
            ...data,
            pages: data.pages.map((p) => ({ ...p, items: p.items.filter((d) => d.id !== id) })),
          },
      );
      return { snapshot };
    },
    onError: (error, _id, context) => {
      for (const [key, data] of context?.snapshot ?? []) client.setQueryData(key, data);
      toast.error(error.message);
    },
    onSuccess: () => {
      toast.success("Document deleted");
    },
    onSettled: () => client.invalidateQueries({ queryKey: ALL }),
  });
}
