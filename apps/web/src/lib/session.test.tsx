import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";
import { alice } from "@/test/fixtures.ts";
import { renderApp } from "@/test/render.tsx";
import { server } from "@/test/server.ts";
import { loginUrl, useLogout, useSession } from "./session.ts";

function Probe() {
  const session = useSession();
  const logout = useLogout();
  return (
    <div>
      <p data-testid="status">{session.status}</p>
      <p data-testid="groups">{session.me?.groups.map((g) => g.name).join(",")}</p>
      <button type="button" onClick={() => logout.mutate()}>
        out
      </button>
    </div>
  );
}

describe("useSession", () => {
  it("is loading first, then signed in with the user's groups", async () => {
    server.use(http.get("*/api/me", () => HttpResponse.json(alice)));
    renderApp(<Probe />);
    expect(screen.getByTestId("status")).toHaveTextContent("loading");
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("signed-in"));
    expect(screen.getByTestId("groups")).toHaveTextContent("eng,sales");
  });

  it("treats 401 as signed out, not as an error", async () => {
    server.use(http.get("*/api/me", () => HttpResponse.json({ detail: "x" }, { status: 401 })));
    renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("signed-out"));
  });

  it("reports a server failure as an error state", async () => {
    server.use(http.get("*/api/me", () => new HttpResponse("boom", { status: 500 })));
    renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("error"));
  });
});

describe("useLogout", () => {
  it("posts to /auth/logout with the CSRF header, then shows signed out and drops cached data", async () => {
    let header: string | null = null;
    server.use(
      http.get("*/api/me", () => HttpResponse.json(alice)),
      http.post("*/auth/logout", ({ request }) => {
        header = request.headers.get("x-requested-with");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { client } = renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("signed-in"));
    client.setQueryData(["documents"], { secret: "cached" });

    await userEvent.click(screen.getByRole("button", { name: "out" }));

    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("signed-out"));
    expect(header).toBeTruthy();
    expect(client.getQueryData(["documents"])).toBeUndefined();
  });
});

describe("loginUrl", () => {
  it("sends the user to the BFF and remembers where they were", () => {
    expect(loginUrl("/documents?q=plan")).toBe("/auth/login?returnTo=%2Fdocuments%3Fq%3Dplan");
  });

  it("only remembers same-site paths", () => {
    expect(loginUrl("https://evil.test/")).toBe("/auth/login?returnTo=%2F");
    expect(loginUrl("//evil.test")).toBe("/auth/login?returnTo=%2F");
  });
});
