import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { mockBackend } from "@/test/backend.ts";
import { doc, ENG, event } from "@/test/fixtures.ts";
import { renderApp } from "@/test/render.tsx";
import { server } from "@/test/server.ts";
import { AppRoutes } from "./app-routes.tsx";

beforeEach(() => {
  localStorage.clear();
  document.documentElement.classList.remove("dark");
});

describe("session gate", () => {
  it("shows a loading screen, then a sign-in page that returns you where you were headed", async () => {
    mockBackend({ me: null });
    renderApp(<AppRoutes />, { route: "/documents" });
    expect(screen.getByRole("status", { name: /loading/i })).toBeInTheDocument();
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link).toHaveAttribute("href", "/auth/login?returnTo=%2Fdocuments");
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("explains a failed session check and lets you retry", async () => {
    mockBackend();
    server.use(http.get("*/api/me", () => HttpResponse.json({ detail: "x" }, { status: 400 })));
    renderApp(<AppRoutes />);
    expect(await screen.findByText("Could not check your session")).toBeInTheDocument();
    server.resetHandlers();
    mockBackend({ docs: [] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("navigation")).toBeInTheDocument();
  });
});

describe("shell", () => {
  it("lists the three sections and marks the current one", async () => {
    mockBackend();
    renderApp(<AppRoutes />, { route: "/documents" });
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(
      within(nav)
        .getAllByRole("link")
        .map((a) => a.textContent),
    ).toEqual(["Overview", "Documents", "Activity"]);
    expect(within(nav).getByRole("link", { name: "Documents" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
  });

  it("navigates without reloading", async () => {
    mockBackend({ docs: [doc(1)] });
    renderApp(<AppRoutes />);
    await userEvent.click(await screen.findByRole("link", { name: "Documents" }));
    expect(await screen.findByRole("heading", { name: "Documents" })).toBeInTheDocument();
  });

  it("shows a friendly page for unknown addresses", async () => {
    mockBackend();
    renderApp(<AppRoutes />, { route: "/nope" });
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to overview" })).toHaveAttribute("href", "/");
  });

  it("opens the same navigation in a drawer on small screens", async () => {
    mockBackend();
    renderApp(<AppRoutes />);
    await screen.findByRole("navigation", { name: "Main" });
    await userEvent.click(screen.getByRole("button", { name: "Open menu" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("link", { name: "Activity" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("link", { name: "Activity" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await screen.findByRole("heading", { name: "Activity" })).toBeInTheDocument();
  });

  it("signs out through the user menu and lands on the sign-in page", async () => {
    mockBackend();
    let csrf: string | null = null;
    server.use(
      http.post("*/auth/logout", ({ request }) => {
        csrf = request.headers.get("x-requested-with");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderApp(<AppRoutes />);
    await userEvent.click(await screen.findByRole("button", { name: "Account menu" }));
    expect(within(await screen.findByRole("menu")).getByText("eng")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(csrf).toBeTruthy();
  });
});

describe("theme", () => {
  it("toggles dark mode on the page and remembers it", async () => {
    mockBackend();
    renderApp(<AppRoutes />);
    await userEvent.click(await screen.findByRole("button", { name: "Toggle theme" }));
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("lab-theme")).toBe("dark");
    await userEvent.click(screen.getByRole("button", { name: "Toggle theme" }));
    expect(document.documentElement).not.toHaveClass("dark");
    expect(localStorage.getItem("lab-theme")).toBe("light");
  });

  it("starts from the saved choice", async () => {
    localStorage.setItem("lab-theme", "dark");
    mockBackend();
    renderApp(<AppRoutes />);
    await screen.findByRole("navigation", { name: "Main" });
    expect(document.documentElement).toHaveClass("dark");
  });
});

describe("overview", () => {
  it("summarises documents and groups and links to recent work", async () => {
    mockBackend({ docs: [doc(1), doc(2, { group_id: ENG }), doc(3)] });
    renderApp(<AppRoutes />);
    const docs = await screen.findByRole("region", { name: "Documents summary" });
    expect(await within(docs).findByText("3")).toBeInTheDocument();
    const groups = screen.getByRole("region", { name: "Groups summary" });
    expect(within(groups).getByText("2")).toBeInTheDocument();
    expect(within(groups).getByText("eng")).toBeInTheDocument();
    const recent = screen.getByRole("region", { name: "Recent documents" });
    expect(await within(recent).findByText("Document 2")).toBeInTheDocument();
  });

  it("lists at most five recent documents", async () => {
    mockBackend({ docs: [1, 2, 3, 4, 5, 6, 7].map((n) => doc(n)) });
    renderApp(<AppRoutes />);
    const recent = await screen.findByRole("region", { name: "Recent documents" });
    await within(recent).findByText("Document 1");
    expect(within(recent).getAllByRole("listitem")).toHaveLength(5);
  });

  it("says 50+ when more pages exist", async () => {
    mockBackend({ docs: [1, 2, 3].map((n) => doc(n)), pageSize: 2 });
    renderApp(<AppRoutes />);
    const docs = await screen.findByRole("region", { name: "Documents summary" });
    expect(await within(docs).findByText("2+")).toBeInTheDocument();
  });

  it("invites the first document when there are none", async () => {
    mockBackend({ docs: [] });
    renderApp(<AppRoutes />);
    const recent = await screen.findByRole("region", { name: "Recent documents" });
    expect(await within(recent).findByText("Nothing here yet")).toBeInTheDocument();
    expect(within(recent).getByRole("link", { name: "Write a document" })).toHaveAttribute(
      "href",
      "/documents",
    );
  });
});

describe("activity", () => {
  const open = () => renderApp(<AppRoutes />, { route: "/activity" });
  const search = async (id: string) => {
    await userEvent.type(await screen.findByLabelText("Trace ID"), id);
    await userEvent.click(screen.getByRole("button", { name: "Look up" }));
  };

  it("asks for a trace id first and rejects a malformed one without calling the API", async () => {
    const backend = mockBackend();
    open();
    expect(
      await screen.findByText("Enter a trace ID to see what happened, in order."),
    ).toBeInTheDocument();
    await search("hello");
    expect(await screen.findByText("Trace IDs look like trc_demo_one")).toBeInTheDocument();
    expect(backend.calls.some((c) => c.path.endsWith("/provenance"))).toBe(false);
  });

  it("shows the events oldest first with readable labels", async () => {
    const backend = mockBackend({
      events: [
        event(1, { kind: "run_started" }),
        event(2, { kind: "pr_opened", head_sha: "abcdef1234567890" }),
        event(3, { kind: "ci_passed" }),
      ],
    });
    open();
    await search("trc_demo_one");
    const list = await screen.findByRole("list", { name: "Events" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      expect.stringContaining("Run started"),
      expect.stringContaining("Pull request opened"),
      expect.stringContaining("CI passed"),
    ]);
    expect(items[1]).toHaveTextContent("abcdef1");
    expect(backend.calls.find((c) => c.path.endsWith("/provenance"))?.search).toContain(
      "trace_id=trc_demo_one",
    );
  });

  it("keeps the trace id in the address so the page can be shared", async () => {
    mockBackend({ events: [event(1)] });
    renderApp(<AppRoutes />, { route: "/activity?trace=trc_demo_one" });
    expect(await screen.findByRole("list", { name: "Events" })).toBeInTheDocument();
    expect(screen.getByLabelText("Trace ID")).toHaveValue("trc_demo_one");
  });

  it("says when a trace has no events and when the lookup fails", async () => {
    const backend = mockBackend({ events: [] });
    open();
    await search("trc_unknown_x");
    expect(await screen.findByText("No events for trc_unknown_x")).toBeInTheDocument();
    backend.failNext = { method: "GET", status: 400, detail: "bad trace" };
    await userEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText("bad trace")).toBeInTheDocument();
  });
});
