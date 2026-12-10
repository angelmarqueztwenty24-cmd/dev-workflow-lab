"""BDD steps. Gherkin lives in features/documents.feature; this file maps sentences to code."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from labapi.testing import DOCS, GROUPS, USERS
from labcli import main as cli
from labcli._client import AuthenticatedClient
from pytest_bdd import given, parsers, scenarios, then, when
from typer.testing import CliRunner, Result

scenarios("features/documents.feature")

DOC_TITLES = DOCS


@dataclass
class Ctx:
    result: Result | None = None
    user: str = ""
    page_size: int = 50
    runs: list[Result] = field(default_factory=list)


@pytest.fixture
def ctx() -> Ctx:
    return Ctx()


@pytest.fixture
def run_as(api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """Run the CLI as a user, wired to the in-process API instead of a network socket."""

    def run(user: str, *args: str) -> Result:
        def build(api_url: str, user_id: str | None) -> AuthenticatedClient:
            client = AuthenticatedClient(
                base_url="http://testserver",
                token=user_id or "",
                prefix="",
                auth_header_name="X-User-Id",
            )
            # The generated client only applies auth headers when it builds its own httpx
            # client, so with an injected in-process client we set the header ourselves.
            api_client.headers["X-User-Id"] = user_id or ""
            return client.set_httpx_client(api_client)

        monkeypatch.setattr(cli, "build_client", build)
        return CliRunner().invoke(cli.app, ["--user", str(USERS[user]), *args])

    return run


@given("the users matrix is seeded")
def _seeded(seeded: None) -> None:
    pass


@when(parsers.parse("{user} lists documents"))
def _list(ctx: Ctx, run_as: Callable[..., Result], user: str) -> None:
    ctx.result = run_as(user, "docs", "list")


def _cursor_in(result: Result) -> str | None:
    found = re.search(r"^next: (\S+)$", result.output, re.M)
    return found.group(1) if found else None


@when(parsers.parse("{user} lists documents with a page size of {size:d}"))
def _first_page(ctx: Ctx, run_as: Callable[..., Result], user: str, size: int) -> None:
    ctx.user, ctx.page_size = user, size
    ctx.result = run_as(user, "docs", "list", "--limit", str(size))


@when("alice asks for the next page")
def _next_page(ctx: Ctx, run_as: Callable[..., Result]) -> None:
    assert ctx.result is not None
    cursor = _cursor_in(ctx.result)
    assert cursor, ctx.result.output
    ctx.result = run_as(ctx.user, "docs", "list", "--limit", str(ctx.page_size), "--after", cursor)


@when(parsers.parse('{user} lists documents after the cursor "{cursor}"'))
def _bad_cursor(ctx: Ctx, run_as: Callable[..., Result], user: str, cursor: str) -> None:
    ctx.result = run_as(user, "docs", "list", "--after", cursor)


@then("the output offers a next page")
def _has_next(ctx: Ctx) -> None:
    assert ctx.result is not None
    assert _cursor_in(ctx.result), ctx.result.output


@then("the output offers no next page")
def _no_next(ctx: Ctx) -> None:
    assert ctx.result is not None
    assert _cursor_in(ctx.result) is None, ctx.result.output


@when(parsers.parse('{user} gets document "{doc}"'))
def _get(ctx: Ctx, run_as: Callable[..., Result], user: str, doc: str) -> None:
    ctx.result = run_as(user, "docs", "get", str(DOC_TITLES[doc]))


@when(parsers.parse('{user} searches documents for "{text}"'))
def _search(ctx: Ctx, run_as: Callable[..., Result], user: str, text: str) -> None:
    ctx.result = run_as(user, "docs", "list", "--query", text)


@when(parsers.parse('{user} renames document "{doc}" to "{title}"'))
def _rename(ctx: Ctx, run_as: Callable[..., Result], user: str, doc: str, title: str) -> None:
    ctx.result = run_as(user, "docs", "update", str(DOC_TITLES[doc]), "--title", title)


@when(parsers.parse('{user} deletes document "{doc}"'))
def _delete(ctx: Ctx, run_as: Callable[..., Result], user: str, doc: str) -> None:
    ctx.result = run_as(user, "docs", "delete", str(DOC_TITLES[doc]))


@when(parsers.parse('{user} creates a document in group "{group}"'))
def _create_in_group(ctx: Ctx, run_as: Callable[..., Result], user: str, group: str) -> None:
    ctx.result = run_as(user, "docs", "create", "New doc", "--group", str(GROUPS[group]))


@when(parsers.parse('{user} creates a private document titled "{title}"'))
def _create_private(ctx: Ctx, run_as: Callable[..., Result], user: str, title: str) -> None:
    ctx.result = run_as(user, "docs", "create", title)


@then("the command succeeds")
def _ok(ctx: Ctx) -> None:
    assert ctx.result is not None
    assert ctx.result.exit_code == 0, (ctx.result.output, repr(ctx.result.exception))


@then(parsers.parse('the command fails with "{text}"'))
def _fails(ctx: Ctx, text: str) -> None:
    assert ctx.result is not None
    assert ctx.result.exit_code == 1, ctx.result.output
    assert text in ctx.result.output


@then(parsers.re(r'the output lists exactly "(?P<titles>.*)"'))
def _lists_exactly(ctx: Ctx, titles: str) -> None:
    assert ctx.result is not None
    got = sorted(re.findall(r"^[0-9a-f-]{36}  (.+?)  \(owner", ctx.result.output, re.M))
    assert got == sorted(t.strip() for t in titles.split(",") if t.strip())


@then(parsers.parse('the output does not mention "{text}"'))
def _absent(ctx: Ctx, text: str) -> None:
    assert ctx.result is not None
    assert text not in ctx.result.output
