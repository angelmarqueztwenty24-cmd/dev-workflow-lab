import { MoreHorizontalIcon, PlusIcon, SearchIcon, XIcon } from "lucide-react";
import { useState } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog.tsx";
import { Badge } from "@/components/ui/badge.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent } from "@/components/ui/card.tsx";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Skeleton } from "@/components/ui/skeleton.tsx";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table.tsx";
import { type Doc, useDeleteDocument, useDocuments } from "@/lib/documents.ts";
import { useSession } from "@/lib/session.ts";
import { useDebounced } from "@/lib/use-debounced.ts";
import { DocumentDialog } from "./document-dialog.tsx";

const date = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });

export function DocumentsPage() {
  const { me } = useSession();
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim(), 300);
  const query = useDocuments(q);
  const remove = useDeleteDocument();
  const [dialog, setDialog] = useState<{ editing?: Doc } | null>(null);
  const [toDelete, setToDelete] = useState<Doc | null>(null);

  const docs = query.data?.pages.flatMap((p) => p.items) ?? [];
  const groupName = (id: string | null | undefined) =>
    id ? (me?.groups.find((g) => g.id === id)?.name ?? "Group") : "Private";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-semibold text-2xl tracking-tight">Documents</h1>
          <p className="text-muted-foreground text-sm">Private notes and what your groups share.</p>
        </div>
        <Button onClick={() => setDialog({})}>
          <PlusIcon /> New document
        </Button>
      </div>

      <div className="relative max-w-sm">
        <SearchIcon className="-translate-y-1/2 absolute top-1/2 left-3 size-4 text-muted-foreground" />
        <Input
          type="search"
          aria-label="Search documents"
          placeholder="Search title or body"
          className="pr-9 pl-9"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        {search && (
          <Button
            variant="ghost"
            size="icon"
            aria-label="Clear search"
            className="-translate-y-1/2 absolute top-1/2 right-0 size-8"
            onClick={() => setSearch("")}
          >
            <XIcon />
          </Button>
        )}
      </div>

      <Card className="overflow-hidden py-0">
        <CardContent className="p-0">
          {query.isPending ? (
            <div role="status" aria-label="Loading documents" className="space-y-3 p-6">
              {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-8 w-full" />
              ))}
            </div>
          ) : query.isError ? (
            <div className="space-y-3 p-8 text-center">
              <p className="font-medium">Could not load documents</p>
              <p className="text-muted-foreground text-sm">{query.error.message}</p>
              <Button variant="outline" onClick={() => query.refetch()}>
                Try again
              </Button>
            </div>
          ) : docs.length === 0 ? (
            <div className="space-y-3 p-10 text-center">
              {q ? (
                <p className="font-medium">No documents match “{q}”</p>
              ) : (
                <>
                  <p className="font-medium">No documents yet</p>
                  <p className="text-muted-foreground text-sm">
                    Write one, then decide who may read it.
                  </p>
                  <Button onClick={() => setDialog({})}>Create your first document</Button>
                </>
              )}
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Title</TableHead>
                  <TableHead>Group</TableHead>
                  <TableHead>Owner</TableHead>
                  <TableHead>Updated</TableHead>
                  <TableHead className="w-12" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {docs.map((d) => {
                  const mine = d.owner_id === me?.user_id;
                  return (
                    <TableRow key={d.id} className="h-14">
                      <TableCell className="font-medium">{d.title}</TableCell>
                      <TableCell>
                        <Badge variant={d.group_id ? "secondary" : "outline"}>
                          {groupName(d.group_id)}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {mine ? "You" : "Teammate"}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {date.format(new Date(d.updated_at))}
                      </TableCell>
                      <TableCell>
                        {mine && (
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button
                                variant="ghost"
                                size="icon"
                                aria-label={`Actions for ${d.title}`}
                              >
                                <MoreHorizontalIcon />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem onSelect={() => setDialog({ editing: d })}>
                                Edit
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                variant="destructive"
                                onSelect={() => setToDelete(d)}
                              >
                                Delete
                              </DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {query.hasNextPage && (
        <div className="flex justify-center">
          <Button
            variant="outline"
            disabled={query.isFetchingNextPage}
            onClick={() => query.fetchNextPage()}
          >
            Load more
          </Button>
        </div>
      )}

      {me && (
        <DocumentDialog
          open={dialog !== null}
          onOpenChange={(open) => !open && setDialog(null)}
          me={me}
          editing={dialog?.editing}
        />
      )}

      <AlertDialog open={toDelete !== null} onOpenChange={(open) => !open && setToDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete “{toDelete?.title}”?</AlertDialogTitle>
            <AlertDialogDescription>This cannot be undone.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => toDelete && remove.mutate(toDelete.id)}>
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
