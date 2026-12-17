import { type FormEvent, useState } from "react";
import { useSearchParams } from "react-router";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Label } from "@/components/ui/label.tsx";
import { Skeleton } from "@/components/ui/skeleton.tsx";
import { type ProvenanceEvent, TRACE_ID, useProvenance } from "@/lib/provenance.ts";

const LABELS: Record<ProvenanceEvent["kind"], string> = {
  run_started: "Run started",
  commit: "Commit",
  pr_opened: "Pull request opened",
  review_approved: "Review approved",
  ci_passed: "CI passed",
  deployed: "Deployed",
};
const time = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function ActivityPage() {
  const [params, setParams] = useSearchParams();
  const trace = params.get("trace") ?? "";
  const [input, setInput] = useState(trace);
  const [formError, setFormError] = useState<string>();
  const query = useProvenance(trace || undefined);

  function submit(event: FormEvent) {
    event.preventDefault();
    const value = input.trim();
    if (!TRACE_ID.test(value)) {
      setFormError("Trace IDs look like trc_demo_one");
      return;
    }
    setFormError(undefined);
    if (value === trace) void query.refetch();
    else setParams({ trace: value });
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-semibold text-2xl tracking-tight">Activity</h1>
        <p className="text-muted-foreground text-sm">
          Follow one piece of work from start to deploy.
        </p>
      </div>
      <form onSubmit={submit} className="flex max-w-md flex-wrap items-end gap-2" noValidate>
        <div className="grid flex-1 gap-2">
          <Label htmlFor="trace">Trace ID</Label>
          <Input
            id="trace"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="trc_demo_one"
            aria-invalid={formError ? true : undefined}
          />
        </div>
        <Button type="submit">Look up</Button>
        {formError && <p className="basis-full text-destructive text-sm">{formError}</p>}
      </form>

      <Card>
        <CardContent>
          {!trace ? (
            <p className="py-6 text-center text-muted-foreground text-sm">
              Enter a trace ID to see what happened, in order.
            </p>
          ) : !TRACE_ID.test(trace) ? (
            <p className="py-6 text-center text-muted-foreground text-sm">
              Trace IDs look like trc_demo_one
            </p>
          ) : query.isError ? (
            <div className="space-y-3 py-6 text-center">
              <p className="font-medium">Could not load events</p>
              <p className="text-muted-foreground text-sm">{query.error.message}</p>
            </div>
          ) : query.isPending ? (
            <div role="status" aria-label="Loading events" className="space-y-3">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : query.data.length === 0 ? (
            <p className="py-6 text-center font-medium">No events for {trace}</p>
          ) : (
            <ol aria-label="Events" className="relative space-y-6 border-l pl-6">
              {query.data.map((e) => (
                <li key={e.id} className="relative">
                  <span className="-left-[1.9rem] absolute top-1.5 size-3 rounded-full border-2 border-background bg-primary" />
                  <p className="font-medium text-sm">{LABELS[e.kind]}</p>
                  <p className="text-muted-foreground text-xs">
                    {time.format(new Date(e.occurred_at))}
                    {e.head_sha && (
                      <>
                        {" "}
                        · <code>{e.head_sha.slice(0, 7)}</code>
                      </>
                    )}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
