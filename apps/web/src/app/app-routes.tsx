import { Link, Route, Routes } from "react-router";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Skeleton } from "@/components/ui/skeleton.tsx";
import { ActivityPage } from "@/features/activity/activity-page.tsx";
import { DocumentsPage } from "@/features/documents/documents-page.tsx";
import { OverviewPage } from "@/features/overview/overview-page.tsx";
import { useSession } from "@/lib/session.ts";
import { useTheme } from "@/lib/theme.ts";
import { Shell } from "./shell.tsx";
import { SignInPage } from "./sign-in.tsx";

function NotFound() {
  return (
    <div className="space-y-3 py-16 text-center">
      <h1 className="font-semibold text-2xl">Page not found</h1>
      <p className="text-muted-foreground text-sm">That address does not exist here.</p>
      <Button asChild variant="outline">
        <Link to="/">Back to overview</Link>
      </Button>
    </div>
  );
}

export function AppRoutes() {
  const session = useSession();
  const { theme, toggle } = useTheme();

  if (session.status === "loading") {
    return (
      <div role="status" aria-label="Loading" className="space-y-4 p-8">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (session.status === "error") {
    return (
      <main className="flex min-h-screen items-center justify-center p-4">
        <Card className="max-w-sm">
          <CardContent className="space-y-3 text-center">
            <p className="font-medium">Could not check your session</p>
            <p className="text-muted-foreground text-sm">{session.error?.message}</p>
            <Button variant="outline" onClick={() => session.refetch()}>
              Try again
            </Button>
          </CardContent>
        </Card>
      </main>
    );
  }
  if (session.status === "signed-out" || !session.me) return <SignInPage />;

  return (
    <Routes>
      <Route element={<Shell me={session.me} theme={theme} onToggleTheme={toggle} />}>
        <Route index element={<OverviewPage />} />
        <Route path="documents" element={<DocumentsPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
