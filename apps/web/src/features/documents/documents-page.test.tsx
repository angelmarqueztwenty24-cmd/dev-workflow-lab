import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { mockBackend } from "@/test/backend.ts";
import { BOB, doc, ENG } from "@/test/fixtures.ts";
import { renderApp } from "@/test/render.tsx";
import { DocumentsPage } from "./documents-page.tsx";

const rowOf = (title: string) => screen.getByRole("row", { name: new RegExp(title) });

async function open(
  docs = [doc(1), doc(2, { group_id: ENG }), doc(3, { owner_id: BOB })],
  pageSize?: number,
) {
  const backend = mockBackend({ docs, pageSize });
  const view = renderApp(<DocumentsPage />);
  return { backend, ...view };
}

describe("listing", () => {
  it("shows a loading state, then the documents with group and owner", async () => {
    await open();
    expect(screen.getByRole("status", { name: /loading documents/i })).toBeInTheDocument();
    expect(await screen.findByText("Document 1")).toBeInTheDocument();
    expect(within(rowOf("Document 1")).getByText("Private")).toBeInTheDocument();
    expect(within(rowOf("Document 1")).getByText("You")).toBeInTheDocument();
    expect(within(rowOf("Document 2")).getByText("eng")).toBeInTheDocument();
    expect(within(rowOf("Document 3")).queryByText("You")).not.toBeInTheDocument();
  });

  it("explains an empty library and offers the first step", async () => {
    await open([]);
    expect(await screen.findByText("No documents yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create your first document" })).toBeInTheDocument();
  });

  it("pages with a Load more button until the cursor runs out", async () => {
    const docs = [1, 2, 3, 4, 5].map((n) => doc(n));
    const { backend } = await open(docs, 2);
    await screen.findByText("Document 1");
    expect(screen.getAllByRole("row")).toHaveLength(1 + 2);
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    await screen.findByText("Document 3");
    expect(screen.getAllByRole("row")).toHaveLength(1 + 4);
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    await screen.findByText("Document 5");
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
    expect(backend.calls.filter((c) => c.path.endsWith("/documents")).map((c) => c.search)).toEqual(
      [
        expect.stringContaining("limit="),
        expect.stringContaining("after=2"),
        expect.stringContaining("after=4"),
      ],
    );
  });

  it("shows the API's message and a retry when loading fails", async () => {
    const backend = mockBackend({ docs: [doc(1)] });
    backend.failNext = { method: "GET", status: 400, detail: "bad request" };
    renderApp(<DocumentsPage />);
    expect(
      await screen.findByText(/could not load documents/i, undefined, { timeout: 4000 }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Document 1")).toBeInTheDocument();
  });
});

describe("search", () => {
  it("asks the server with q after a short pause and shows only matches", async () => {
    const { backend } = await open([
      doc(1, { title: "Quarterly plan" }),
      doc(2, { title: "Retro notes" }),
    ]);
    await screen.findByText("Quarterly plan");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search documents" }), "plan");
    await waitFor(() => expect(screen.queryByText("Retro notes")).not.toBeInTheDocument());
    expect(screen.getByText("Quarterly plan")).toBeInTheDocument();
    // One request for the finished word, not one per keystroke.
    const searches = backend.calls.filter((c) => c.search.includes("q="));
    expect(searches).toHaveLength(1);
    expect(searches[0]?.search).toContain("q=plan");
  });

  it("says nothing matched and lets you clear the search", async () => {
    await open();
    await screen.findByText("Document 1");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search documents" }), "zzz");
    expect(await screen.findByText("No documents match “zzz”")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(await screen.findByText("Document 1")).toBeInTheDocument();
  });
});

describe("creating", () => {
  it("validates the title before calling the server", async () => {
    const { backend } = await open();
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: "New document" }));
    await userEvent.click(screen.getByRole("button", { name: "Create document" }));
    expect(await screen.findByText("Title is required")).toBeInTheDocument();
    expect(backend.calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("creates a document in a chosen group, closes the dialog, toasts and lists it first", async () => {
    const { backend } = await open();
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: "New document" }));
    await userEvent.type(screen.getByLabelText("Title"), "Launch plan");
    await userEvent.type(screen.getByLabelText("Body"), "Steps.");
    await userEvent.selectOptions(screen.getByLabelText("Group"), "eng");
    await userEvent.click(screen.getByRole("button", { name: "Create document" }));

    expect(await screen.findByText("Document created")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const post = backend.calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({ title: "Launch plan", body: "Steps.", group_id: ENG });
    expect(post?.headers.get("x-requested-with")).toBeTruthy();
    const rows = await screen.findAllByRole("row");
    expect(rows[1]).toHaveTextContent("Launch plan");
  });

  it("offers Private first and only the user's own groups", async () => {
    await open();
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: "New document" }));
    const options = within(screen.getByLabelText("Group"))
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(options).toEqual(["Private (only me)", "eng", "sales"]);
  });

  it("keeps the dialog open and shows the API's reason when the server refuses", async () => {
    const { backend } = await open();
    backend.deniedGroups.add(ENG);
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: "New document" }));
    await userEvent.type(screen.getByLabelText("Title"), "Nope");
    await userEvent.selectOptions(screen.getByLabelText("Group"), "eng");
    await userEvent.click(screen.getByRole("button", { name: "Create document" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You may only read in that group.");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.queryByText("Nope")).not.toBeInTheDocument();
  });
});

describe("editing and deleting", () => {
  it("offers actions only on the user's own documents", async () => {
    await open();
    await screen.findByText("Document 1");
    expect(
      within(rowOf("Document 1")).getByRole("button", { name: /actions for document 1/i }),
    ).toBeInTheDocument();
    expect(within(rowOf("Document 3")).queryByRole("button")).not.toBeInTheDocument();
  });

  it("edits title and body in a prefilled dialog and shows the new title", async () => {
    const { backend } = await open();
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: /actions for document 1/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const title = screen.getByLabelText("Title");
    expect(title).toHaveValue("Document 1");
    expect(screen.queryByLabelText("Group")).not.toBeInTheDocument();
    await userEvent.clear(title);
    await userEvent.type(title, "Renamed");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Document updated")).toBeInTheDocument();
    expect(await screen.findByText("Renamed")).toBeInTheDocument();
    expect(backend.calls.find((c) => c.method === "PATCH")?.body).toEqual({
      title: "Renamed",
      body: "Body of document 1.",
    });
  });

  it("asks before deleting, and Cancel changes nothing", async () => {
    const { backend } = await open();
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: /actions for document 1/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    expect(await screen.findByText("Delete “Document 1”?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Document 1")).toBeInTheDocument();
    expect(backend.calls.some((c) => c.method === "DELETE")).toBe(false);
  });

  it("removes the row at once, deletes on the server and confirms with a toast", async () => {
    const { backend } = await open();
    await screen.findByText("Document 1");
    await userEvent.click(screen.getByRole("button", { name: /actions for document 1/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByText("Document 1")).not.toBeInTheDocument());
    expect(await screen.findByText("Document deleted")).toBeInTheDocument();
    expect(backend.calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
  });

  it("puts the row back and says why when the delete fails", async () => {
    const { backend } = await open();
    await screen.findByText("Document 1");
    backend.failNext = { method: "DELETE", status: 500, detail: "db down" };
    await userEvent.click(screen.getByRole("button", { name: /actions for document 1/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText("db down", undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(await screen.findByText("Document 1")).toBeInTheDocument();
  });
});
