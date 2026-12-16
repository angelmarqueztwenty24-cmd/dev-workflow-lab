import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { Toaster } from "@/components/ui/sonner.tsx";
import { createQueryClient } from "@/lib/query-client.ts";

/** Render with the same providers as the real app, a fresh cache, and a chosen URL. */
export function renderApp(ui: ReactElement, { route = "/" }: { route?: string } = {}) {
  const client = createQueryClient({ retryDelay: 0 });
  const utils = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
      <Toaster />
    </QueryClientProvider>,
  );
  return { client, ...utils };
}
