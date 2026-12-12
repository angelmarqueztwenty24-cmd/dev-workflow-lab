from http import HTTPStatus
from typing import Any, cast
from urllib.parse import quote

import httpx2

from ...client import AuthenticatedClient, Client
from ...types import Response, UNSET
from ... import errors

from ...models.error_detail import ErrorDetail
from ...models.http_validation_error import HTTPValidationError
from ...models.provenance_event import ProvenanceEvent
from ...types import UNSET, Unset
from typing import cast



def _get_kwargs(
    *,
    trace_id: str,
    limit: int | Unset = 200,

) -> dict[str, Any]:
    

    

    params: dict[str, Any] = {}

    params["trace_id"] = trace_id

    params["limit"] = limit


    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}


    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/provenance",
        "params": params,
    }


    return _kwargs



def _parse_response(*, client: AuthenticatedClient | Client, response: httpx2.Response) -> ErrorDetail | HTTPValidationError | list[ProvenanceEvent] | None:
    if response.status_code == 200:
        response_200 = []
        _response_200 = response.json()
        for response_200_item_data in (_response_200):
            response_200_item = ProvenanceEvent.from_dict(response_200_item_data)



            response_200.append(response_200_item)

        return response_200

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


def _build_response(*, client: AuthenticatedClient | Client, response: httpx2.Response) -> Response[ErrorDetail | HTTPValidationError | list[ProvenanceEvent]]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient,
    trace_id: str,
    limit: int | Unset = 200,

) -> Response[ErrorDetail | HTTPValidationError | list[ProvenanceEvent]]:
    """ List Events

     The timeline of one trace, oldest first.

    Args:
        trace_id (str):
        limit (int | Unset):  Default: 200.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[ErrorDetail | HTTPValidationError | list[ProvenanceEvent]]
     """


    kwargs = _get_kwargs(
        trace_id=trace_id,
limit=limit,

    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)

def sync(
    *,
    client: AuthenticatedClient,
    trace_id: str,
    limit: int | Unset = 200,

) -> ErrorDetail | HTTPValidationError | list[ProvenanceEvent] | None:
    """ List Events

     The timeline of one trace, oldest first.

    Args:
        trace_id (str):
        limit (int | Unset):  Default: 200.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        ErrorDetail | HTTPValidationError | list[ProvenanceEvent]
     """


    return sync_detailed(
        client=client,
trace_id=trace_id,
limit=limit,

    ).parsed

async def asyncio_detailed(
    *,
    client: AuthenticatedClient,
    trace_id: str,
    limit: int | Unset = 200,

) -> Response[ErrorDetail | HTTPValidationError | list[ProvenanceEvent]]:
    """ List Events

     The timeline of one trace, oldest first.

    Args:
        trace_id (str):
        limit (int | Unset):  Default: 200.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[ErrorDetail | HTTPValidationError | list[ProvenanceEvent]]
     """


    kwargs = _get_kwargs(
        trace_id=trace_id,
limit=limit,

    )

    response = await client.get_async_httpx_client().request(
        **kwargs
    )

    return _build_response(client=client, response=response)

async def asyncio(
    *,
    client: AuthenticatedClient,
    trace_id: str,
    limit: int | Unset = 200,

) -> ErrorDetail | HTTPValidationError | list[ProvenanceEvent] | None:
    """ List Events

     The timeline of one trace, oldest first.

    Args:
        trace_id (str):
        limit (int | Unset):  Default: 200.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx2.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        ErrorDetail | HTTPValidationError | list[ProvenanceEvent]
     """


    return (await asyncio_detailed(
        client=client,
trace_id=trace_id,
limit=limit,

    )).parsed
