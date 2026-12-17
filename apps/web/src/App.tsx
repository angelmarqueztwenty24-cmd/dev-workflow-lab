import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter } from "react-router";
import { AppRoutes } from "@/app/app-routes.tsx";
import { Toaster } from "@/components/ui/sonner.tsx";
import { createQueryClient } from "@/lib/query-client.ts";

export function App() {
  const [client] = useState(() => createQueryClient());
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
      <Toaster richColors />
    </QueryClientProvider>
  );
}
