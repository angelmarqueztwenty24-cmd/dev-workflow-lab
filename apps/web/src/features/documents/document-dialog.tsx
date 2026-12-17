import { type FormEvent, useState } from "react";
import { Button } from "@/components/ui/button.tsx";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog.tsx";
import { Input } from "@/components/ui/input.tsx";
import { Label } from "@/components/ui/label.tsx";
import { NativeSelect } from "@/components/ui/native-select.tsx";
import { Textarea } from "@/components/ui/textarea.tsx";
import { type Doc, useCreateDocument, useUpdateDocument } from "@/lib/documents.ts";
import type { Me } from "@/lib/session.ts";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  me: Me;
  /** Present = edit mode (title and body only; the group cannot change). */
  editing?: Doc;
}

export function DocumentDialog({ open, onOpenChange, me, editing }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {/* Remounted per open so the form always starts from the right values. */}
        <DocumentForm
          key={editing?.id ?? "new"}
          me={me}
          editing={editing}
          onDone={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function DocumentForm({ me, editing, onDone }: { me: Me; editing?: Doc; onDone: () => void }) {
  const create = useCreateDocument();
  const update = useUpdateDocument();
  const mutation = editing ? update : create;
  const [title, setTitle] = useState(editing?.title ?? "");
  const [body, setBody] = useState(editing?.body ?? "");
  const [group, setGroup] = useState("");
  const [titleError, setTitleError] = useState<string>();

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!title.trim()) {
      setTitleError("Title is required");
      return;
    }
    setTitleError(undefined);
    if (editing) {
      update.mutate({ id: editing.id, title: title.trim(), body }, { onSuccess: onDone });
    } else {
      create.mutate(
        { title: title.trim(), body, ...(group ? { group_id: group } : {}) },
        { onSuccess: onDone },
      );
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <DialogHeader>
        <DialogTitle>{editing ? "Edit document" : "New document"}</DialogTitle>
        <DialogDescription>
          {editing
            ? "Change the title or body."
            : "Keep it private or share it with one of your groups."}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-2">
        <Label htmlFor="doc-title">Title</Label>
        <Input
          id="doc-title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          aria-invalid={titleError ? true : undefined}
          maxLength={200}
        />
        {titleError && <p className="text-destructive text-sm">{titleError}</p>}
      </div>
      <div className="grid gap-2">
        <Label htmlFor="doc-body">Body</Label>
        <Textarea id="doc-body" rows={6} value={body} onChange={(e) => setBody(e.target.value)} />
      </div>
      {!editing && (
        <div className="grid gap-2">
          <Label htmlFor="doc-group">Group</Label>
          <NativeSelect
            id="doc-group"
            className="w-full"
            value={group}
            onChange={(e) => setGroup(e.target.value)}
          >
            <option value="">Private (only me)</option>
            {me.groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </NativeSelect>
        </div>
      )}
      {mutation.isError && (
        <p
          role="alert"
          className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-destructive text-sm"
        >
          {mutation.error.message}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" disabled={mutation.isPending}>
          {editing ? "Save changes" : "Create document"}
        </Button>
      </DialogFooter>
    </form>
  );
}
