"""Validate real HTTP responses against docs/assignment/openAPI.json (openapi-core).

Used as an httpx response hook, so every /v1 response in every test is checked against the
contract, not only the fields a test happens to assert.
"""

from functools import cache
from pathlib import Path
from urllib.parse import parse_qs

import httpx
from openapi_core import OpenAPI
from openapi_core.datatypes import RequestParameters
from openapi_core.templating.paths.exceptions import OperationNotFound, PathNotFound
from werkzeug.datastructures import Headers, ImmutableMultiDict

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "docs" / "assignment" / "openAPI.json"
# The contract's server is http://localhost:{port}/v1; the real test port does not matter.
CONTRACT_HOST = "http://localhost:4010"


@cache
def contract() -> OpenAPI:
    return OpenAPI.from_file_path(str(CONTRACT_PATH))


class HttpxOpenAPIRequest:
    def __init__(self, request: httpx.Request) -> None:
        self._request = request
        self.parameters = RequestParameters(
            query=ImmutableMultiDict(parse_qs(request.url.query.decode())),
            header=Headers(dict(request.headers)),
            cookie=ImmutableMultiDict(),
        )

    @property
    def host_url(self) -> str:
        return CONTRACT_HOST

    @property
    def path(self) -> str:
        return self._request.url.path

    @property
    def method(self) -> str:
        return self._request.method.lower()

    @property
    def body(self) -> bytes | None:
        return self._request.content or None

    @property
    def content_type(self) -> str:
        return self._request.headers.get("content-type", "")


class HttpxOpenAPIResponse:
    def __init__(self, response: httpx.Response) -> None:
        self._response = response

    @property
    def status_code(self) -> int:
        return self._response.status_code

    @property
    def content_type(self) -> str:
        return self._response.headers.get("content-type", "").lower()

    @property
    def headers(self) -> Headers:
        return Headers(dict(self._response.headers))

    @property
    def data(self) -> bytes | None:
        return self._response.content or None


def assert_matches_contract(response: httpx.Response) -> None:
    """Raise if the response (status, headers, body) is not allowed by the contract.

    Routes that are not in the contract at all (deliberately unknown paths) are skipped;
    their error shape is asserted explicitly by the tests that call them.
    """
    try:
        contract().validate_response(
            HttpxOpenAPIRequest(response.request), HttpxOpenAPIResponse(response)
        )
    except (PathNotFound, OperationNotFound):
        return


def contract_hook(response: httpx.Response) -> None:
    if response.request.url.path.startswith("/v1"):
        response.read()
        assert_matches_contract(response)
