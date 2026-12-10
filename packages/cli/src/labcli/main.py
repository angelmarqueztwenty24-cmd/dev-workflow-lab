"""lab: a command-line client for the lab API.

Every request goes through the generated client in labcli._client. This file contains no
HTTP code and no URLs. If the API contract changes, regenerate the client (just gen-client)
and the type checker points at exactly the commands that need to change.

This is the "headless first" idea in practice: the whole API can be driven and tested from a
terminal before any UI exists.
"""

import json
from dataclasses import dataclass
from typing import Annotated, Any, NoReturn
from uuid import UUID

import typer

from ._client import AuthenticatedClient
from ._client.api.documents import (
    create_document,
    delete_document,
    get_document,
    list_documents,
    update_document,
)
from ._client.api.identity import me
from ._client.api.system import health
from ._client.models import (
    Document,
    DocumentCreate,
    DocumentPage,
    DocumentUpdate,
    ErrorDetail,
    HTTPValidationError,
    Me,
)
from ._client.types import UNSET, Response

app = typer.Typer(help="Command-line client for the lab API.", no_args_is_help=True)
docs = typer.Typer(help="Work with documents.", no_args_is_help=True)
app.add_typer(docs, name="docs")


@dataclass(frozen=True)
class State:
    api_url: str
    user: str | None
    as_json: bool


def build_client(api_url: str, user: str | None) -> AuthenticatedClient:
    """The one place a client is constructed. Tests replace this to talk to an in-process app.

    The API's contract says identity travels in an X-User-Id header (an apiKey scheme), so we
    configure the generated client to send the token under that header with no prefix.
    """
    return AuthenticatedClient(
        base_url=api_url,
        token=user or "",
        prefix="",
        auth_header_name="X-User-Id",
    )


@app.callback()
def main(
    ctx: typer.Context,
    api_url: Annotated[
        str, typer.Option(envvar="LAB_API_URL", help="Base URL of the lab API.")
    ] = "http://127.0.0.1:8000",
    user: Annotated[
        str | None,
        typer.Option(envvar="LAB_USER_ID", help="Your user id (lab-only identity header)."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON instead of text.")] = False,
) -> None:
    ctx.obj = State(api_url=api_url, user=user, as_json=as_json)


def _client(ctx: typer.Context, *, needs_user: bool = True) -> AuthenticatedClient:
    state: State = ctx.obj
    if needs_user and not state.user:
        typer.echo("Error: provide your identity with --user or LAB_USER_ID", err=True)
        raise typer.Exit(2)
    return build_client(state.api_url, state.user)


def _fail(response: Response[Any]) -> NoReturn:
    """Turn any non-success response into one readable line and a non-zero exit code."""
    parsed = response.parsed
    if isinstance(parsed, ErrorDetail):
        detail = parsed.detail
    elif isinstance(parsed, HTTPValidationError) and isinstance(parsed.detail, list):
        detail = "; ".join(error.msg for error in parsed.detail)
    else:
        detail = response.content.decode(errors="replace") or "no details"
    typer.echo(f"Error: HTTP {int(response.status_code)} - {detail}", err=True)
    raise typer.Exit(1)


def _print_document(state: State, doc: Document) -> None:
    if state.as_json:
        typer.echo(json.dumps(doc.to_dict(), indent=2))
    else:
        group = str(doc.group_id) if doc.group_id else "private"
        typer.echo(f"{doc.id}  {doc.title}  (owner {doc.owner_id}, {group})")


@app.command("health")
def health_cmd(ctx: typer.Context) -> None:
    """Check that the API and its database are up."""
    response = health.sync_detailed(client=_client(ctx, needs_user=False))
    if int(response.status_code) != 200:
        _fail(response)
    typer.echo("ok")


@app.command("whoami")
def whoami(ctx: typer.Context) -> None:
    """Show who the API thinks you are, and your groups."""
    state: State = ctx.obj
    response = me.sync_detailed(client=_client(ctx))
    parsed = response.parsed
    if int(response.status_code) != 200 or not isinstance(parsed, Me):
        _fail(response)
    if state.as_json:
        typer.echo(json.dumps(parsed.to_dict(), indent=2))
    else:
        groups = ", ".join(g.name for g in parsed.groups) or "(none)"
        typer.echo(f"{parsed.user_id}  groups: {groups}")


@docs.command("list")
def docs_list(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option(min=1, max=200, help="Maximum documents to return.")] = 50,
    query: Annotated[
        str | None, typer.Option("--query", "-q", help="Only titles containing this text.")
    ] = None,
    after: Annotated[
        str | None, typer.Option("--after", help="Cursor from a previous page's `next:` line.")
    ] = None,
) -> None:
    """List the documents you are allowed to see, one page at a time."""
    state: State = ctx.obj
    response = list_documents.sync_detailed(
        client=_client(ctx),
        limit=limit,
        q=query if query else UNSET,
        after=after if after else UNSET,
    )
    page = response.parsed
    if int(response.status_code) != 200 or not isinstance(page, DocumentPage):
        _fail(response)
    if state.as_json:
        typer.echo(json.dumps(page.to_dict(), indent=2))
    else:
        for doc in page.items:
            _print_document(state, doc)
        if isinstance(page.next_cursor, str):
            typer.echo(f"next: {page.next_cursor}")


@docs.command("get")
def docs_get(ctx: typer.Context, document_id: UUID) -> None:
    """Show one document."""
    response = get_document.sync_detailed(document_id, client=_client(ctx))
    if int(response.status_code) != 200 or not isinstance(response.parsed, Document):
        _fail(response)
    _print_document(ctx.obj, response.parsed)


@docs.command("create")
def docs_create(
    ctx: typer.Context,
    title: str,
    body: Annotated[str, typer.Option(help="Document text.")] = "",
    group: Annotated[UUID | None, typer.Option(help="Share with this group id.")] = None,
) -> None:
    """Create a document you own, optionally shared with one of your groups."""
    payload = DocumentCreate(title=title, body=body, group_id=group if group else UNSET)
    response = create_document.sync_detailed(client=_client(ctx), body=payload)
    if int(response.status_code) != 201 or not isinstance(response.parsed, Document):
        _fail(response)
    _print_document(ctx.obj, response.parsed)


@docs.command("update")
def docs_update(
    ctx: typer.Context,
    document_id: UUID,
    title: Annotated[str | None, typer.Option(help="New title.")] = None,
    body: Annotated[str | None, typer.Option(help="New text.")] = None,
) -> None:
    """Change a document you own."""
    payload = DocumentUpdate(
        title=title if title is not None else UNSET,
        body=body if body is not None else UNSET,
    )
    response = update_document.sync_detailed(document_id, client=_client(ctx), body=payload)
    if int(response.status_code) != 200 or not isinstance(response.parsed, Document):
        _fail(response)
    _print_document(ctx.obj, response.parsed)


@docs.command("delete")
def docs_delete(ctx: typer.Context, document_id: UUID) -> None:
    """Delete a document you own."""
    response = delete_document.sync_detailed(document_id, client=_client(ctx))
    if int(response.status_code) != 204:
        _fail(response)
    typer.echo("deleted")
