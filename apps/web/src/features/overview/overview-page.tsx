import { Link } from "react-router";
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card.tsx";
import { Skeleton } from "@/components/ui/skeleton.tsx";
import { useDocuments } from "@/lib/documents.ts";
import { useSession } from "@/lib/session.ts";

export function OverviewPage() {
  const { me } = useSession();
  const query = useDocuments("");
  const docs = query.data?.pages.flatMap((p) => p.items) ?? [];
  const count = query.hasNextPage ? `${docs.length}+` : String(docs.length);
  const groups = me?.groups ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-semibold text-2xl tracking-tight">Overview</h1>
        <p className="text-muted-foreground text-sm">What you can see right now.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Card>
          <section aria-label="Documents summary">
            <CardHeader>
              <CardDescription>Documents</CardDescription>
              <CardTitle className="text-3xl">
                {query.isPending ? <Skeleton className="h-9 w-16" /> : query.isError ? "–" : count}
              </CardTitle>
            </CardHeader>
            <CardContent className="text-muted-foreground text-sm">
              Yours and your groups'.
            </CardContent>
          </section>
        </Card>
        <Card>
          <section aria-label="Groups summary">
            <CardHeader>
              <CardDescription>Groups</CardDescription>
              <CardTitle className="text-3xl">{groups.length}</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-2">
              {groups.map((g) => (
                <Badge key={g.id} variant="secondary">
                  {g.name}
                </Badge>
              ))}
            </CardContent>
          </section>
        </Card>
      </div>
      <Card>
        <section aria-label="Recent documents">
          <CardHeader>
            <CardTitle>Recent documents</CardTitle>
          </CardHeader>
          <CardContent>
            {query.isPending ? (
              <Skeleton className="h-20 w-full" />
            ) : query.isError ? (
              <p className="text-muted-foreground text-sm">{query.error.message}</p>
            ) : docs.length === 0 ? (
              <div className="space-y-3 py-4 text-center">
                <p className="font-medium">Nothing here yet</p>
                <Button asChild>
                  <Link to="/documents">Write a document</Link>
                </Button>
              </div>
            ) : (
              <ul className="divide-y">
                {docs.slice(0, 5).map((d) => (
                  <li key={d.id}>
                    <Link
                      to="/documents"
                      className="flex justify-between py-2 text-sm hover:underline"
                    >
                      <span className="font-medium">{d.title}</span>
                      <span className="text-muted-foreground">
                        {d.group_id ? "Shared" : "Private"}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </section>
      </Card>
    </div>
  );
}
