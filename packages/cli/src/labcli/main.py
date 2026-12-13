"""lab: a command-line client for the lab API.

Every request goes through the generated client in labcli._client. This file contains no
HTTP code and no URLs. If the API contract changes, regenerate the client (just gen-client)
and the type checker points at exactly the commands that need to change.

This is the "headless first" idea in practice: the whole API can be driven and tested from a
terminal before any UI exists.
"""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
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
from ._client.api.provenance import list_events, record_event
from ._client.api.system import health
from ._client.models import (
    Document,
    DocumentCreate,
    DocumentPage,
    DocumentUpdate,
    ErrorDetail,
    HTTPValidationError,
    Me,
    ProvenanceEvent,
    ProvenanceEventCreate,
    ProvenanceEventCreateKind,
    ProvenanceEventCreatePayload,
)
from ._client.types import UNSET, Response
from .provenance import parse_trailers

app = typer.Typer(help="Command-line client for the lab API.", no_args_is_help=True)
docs = typer.Typer(help="Work with documents.", no_args_is_help=True)
app.add_typer(docs, name="docs")
prov = typer.Typer(help="Record and read the provenance log.", no_args_is_help=True)
app.add_typer(prov, name="provenance")


@dataclass(frozen=True)
class State:
    api_url: str
    user: str | None
    as_json: bool
    token: str | None = None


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


def build_bearer_client(api_url: str, token: str) -> AuthenticatedClient:
    """A client that sends `Authorization: Bearer <token>`, the real way to sign in."""
    return AuthenticatedClient(base_url=api_url, token=token)


@app.callback()
def main(
    ctx: typer.Context,
    api_url: Annotated[
        str, typer.Option(envvar="LAB_API_URL", help="Base URL of the lab API.")
    ] = "http://127.0.0.1:47101",
    token: Annotated[
        str | None,
        typer.Option(envvar="LAB_TOKEN", help="Access token from the identity provider."),
    ] = None,
    user: Annotated[
        str | None,
        typer.Option(
            envvar="LAB_USER_ID", help="Dev only: user id for an API running in dev-header mode."
        ),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON instead of text.")] = False,
) -> None:
    ctx.obj = State(api_url=api_url, user=user, as_json=as_json, token=token or None)


def _client(ctx: typer.Context, *, needs_user: bool = True) -> AuthenticatedClient:
    state: State = ctx.obj
    if state.token:
        return build_bearer_client(state.api_url, state.token)
    if needs_user and not state.user:
        typer.echo(
            "Error: sign in with --token (or LAB_TOKEN); for a dev-header API use --user",
            err=True,
        )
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


def _git_commit(repo: Path, rev: str) -> tuple[str, str | None, str, str, str]:
    """Read one commit with git itself: (sha, first parent, message, author, committer)."""
    fmt = "%H%x00%P%x00%an%x00%cn%x00%B"
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "log", "-1", f"--format={fmt}", rev],
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        typer.echo(f"Error: cannot read commit {rev!r} in {repo}: {exc}", err=True)
        raise typer.Exit(1) from None
    sha, parents, author, committer, message = done.stdout.split("\x00", 4)
    first_parent = parents.split()[0] if parents.strip() else None
    return sha, first_parent, message, author, committer


@prov.command("record-commit")
def prov_record_commit(
    ctx: typer.Context,
    rev: Annotated[str, typer.Argument(help="Commit to record.")] = "HEAD",
    repo: Annotated[Path, typer.Option(help="Path to the git repository.")] = Path("."),
) -> None:
    """Record a commit as a provenance event, using its Trace-ID and Task-ID trailers.

    Git author and committer are stored as descriptive payload only. The actor of record is
    whoever is authenticated to the API, because author names in git can be set to anything.
    """
    state: State = ctx.obj
    sha, parent, message, author, committer = _git_commit(repo, rev)
    trailers = parse_trailers(message)
    trace_id = trailers.get("trace-id")
    if not trace_id:
        typer.echo(f"Error: commit {sha[:7]} has no Trace-ID trailer", err=True)
        raise typer.Exit(1)
    payload = ProvenanceEventCreate(
        trace_id=trace_id,
        kind=ProvenanceEventCreateKind.COMMIT,
        head_sha=sha,
        base_sha=parent if parent else UNSET,
        task_id=trailers.get("task-id") or UNSET,
        payload=ProvenanceEventCreatePayload.from_dict(
            {
                "subject": message.splitlines()[0] if message.strip() else "",
                "git_author": author,
                "git_committer": committer,
            }
        ),
    )
    response = record_event.sync_detailed(client=_client(ctx), body=payload)
    if int(response.status_code) != 201 or not isinstance(response.parsed, ProvenanceEvent):
        _fail(response)
    if state.as_json:
        typer.echo(json.dumps(response.parsed.to_dict(), indent=2))
    else:
        typer.echo(f"recorded commit {sha[:7]} in {trace_id}")


@prov.command("trace")
def prov_trace(ctx: typer.Context, trace_id: str) -> None:
    """Show the timeline of one trace, oldest first."""
    state: State = ctx.obj
    response = list_events.sync_detailed(client=_client(ctx), trace_id=trace_id)
    events = response.parsed
    if int(response.status_code) != 200 or not isinstance(events, list):
        _fail(response)
    if state.as_json:
        typer.echo(json.dumps([e.to_dict() for e in events], indent=2))
        return
    if not events:
        typer.echo(f"no events for {trace_id}")
        return
    for event in events:
        sha = event.head_sha[:7] if isinstance(event.head_sha, str) else "-"
        task = event.task_id if isinstance(event.task_id, str) else "-"
        typer.echo(
            f"{event.occurred_at:%Y-%m-%d %H:%M:%S}  {event.kind.value:<16} "
            f"{sha}  {task}  by {event.actor_id}"
        )
