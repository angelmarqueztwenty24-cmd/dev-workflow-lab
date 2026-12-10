from http import HTTPStatus
from typing import Any, cast
from urllib.parse import quote

import httpx2

from ...client import AuthenticatedClient, Client
from ...types import Response, UNSET
from ... import errors

from ...models.document_page import DocumentPage
from ...models.error_detail import ErrorDetail
from ...models.http_validation_error import HTTPValidationError
from ...types import UNSET, Unset
from typing import cast



def _get_kwargs(
    *,
    limit: int | Unset = 50,
    q: None | str | Unset = UNSET,
    after: None | str | Unset = UNSET,

) -> dict[str, Any]:
    

    

    params: dict[str, Any] = {}

    params["limit"] = limit

    json_q: None | str | Unset
    if isinstance(q, Unset):
        json_q = UNSET
    else:
        json_q = q
    params["q"] = json_q

    json_after: None | str | Unset
    if isinstance(after, Unset):
        json_after = UNSET
    else:
        json_after = after
    params["after"] = json_after


    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}


    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/documents",
        "params": params,
    }


    return _kwargs



def _parse_response(*, client: AuthenticatedClient | Client, response: httpx2.Response) -> DocumentPage | ErrorDetail | HTTPValidationError | None:
    if response.status_code == 200:
        response_200 = DocumentPage.from_dict(response.json())



        return response_200

    if response.status_code == 400:
        response_400 = ErrorDetail.from_dict(response.json())



        return response_400

    if response.status_code == 401:
        response_401 = ErrorDetail.from_dict(response.json())



        return response_401

    if response.status_code == 422:
        response_422 = HTTPValidationError.from_dict(response.json())



        return response_422

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(*, client: AuthenticatedClient | Client, response: httpx2.Response) -> Response[DocumentPage | ErrorDetail | HTTPValidationError]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient,
    limit: int | Unset = 50,
    q: None | str | Unset = UNSET,
    after: None | str | Unset = UNSET,

) -> Response[DocumentPage | ErrorDetail | HTTPValidationError]:
    """ List Documents

    Args:
        limit (int | Unset):  Default: 50.
        q (None | str | Unset):
        after (None | str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[DocumentPage | ErrorDetail | HTTPValidationError]
     """


    kwargs = _get_kwargs(
        limit=limit,
q=q,
after=after,

    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)

def sync(
    *,
    client: AuthenticatedClient,
    limit: int | Unset = 50,
    q: None | str | Unset = UNSET,
    after: None | str | Unset = UNSET,

) -> DocumentPage | ErrorDetail | HTTPValidationError | None:
    """ List Documents

    Args:
        limit (int | Unset):  Default: 50.
        q (None | str | Unset):
        after (None | str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        DocumentPage | ErrorDetail | HTTPValidationError
     """


    return sync_detailed(
        client=client,
limit=limit,
q=q,
after=after,

    ).parsed

async def asyncio_detailed(
    *,
    client: AuthenticatedClient,
    limit: int | Unset = 50,
    q: None | str | Unset = UNSET,
    after: None | str | Unset = UNSET,

) -> Response[DocumentPage | ErrorDetail | HTTPValidationError]:
    """ List Documents

    Args:
        limit (int | Unset):  Default: 50.
        q (None | str | Unset):
        after (None | str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[DocumentPage | ErrorDetail | HTTPValidationError]
     """


    kwargs = _get_kwargs(
        limit=limit,
q=q,
after=after,

    )

    response = await client.get_async_httpx_client().request(
        **kwargs
    )

    return _build_response(client=client, response=response)

async def asyncio(
    *,
    client: AuthenticatedClient,
    limit: int | Unset = 50,
    q: None | str | Unset = UNSET,
    after: None | str | Unset = UNSET,

) -> DocumentPage | ErrorDetail | HTTPValidationError | None:
    """ List Documents

    Args:
        limit (int | Unset):  Default: 50.
        q (None | str | Unset):
        after (None | str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        DocumentPage | ErrorDetail | HTTPValidationError
     """


    return (await asyncio_detailed(
        client=client,
limit=limit,
q=q,
after=after,

    )).parsed
