"""Replays tests/fixtures/php-reference.json, written by running the PHP adapter.

Every expected value came out of `particle-academy/fancy-git-bitbucket`. The
rows where this port departs from PHP on purpose are counted and named here,
never silently skipped.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from fancy_git import GitError
from fancy_git.http import HttpRequest, HttpResponse, TransportError
from fancy_git.testing import FakeTransport

from fancy_git_bitbucket import BitbucketProvider

REFERENCE = json.loads((Path(__file__).parent / "fixtures" / "php-reference.json").read_text(encoding="utf-8"))
ROWS: list[dict[str, Any]] = REFERENCE["rows"]
TOKEN: str = REFERENCE["token"]

METHODS = {
    "identify": "identify",
    "repository": "repository",
    "listReviews": "list_reviews",
    "getReview": "get_review",
    "createReview": "create_review",
    "compare": "compare",
    "checks": "checks",
}


def answers(row: dict[str, Any]) -> list[HttpResponse | Exception]:
    queue: list[HttpResponse | Exception] = []
    for answer in row["responses"]:
        if "connect" in answer:
            queue.append(TransportError(answer["connect"]))
        else:
            # The reason phrase is the one PHP's Response gave this status: an input, not an output.
            queue.append(HttpResponse(answer["status"], answer["headers"], answer["body"].encode(), answer["reason"]))
    return queue


def replay(row: dict[str, Any]) -> tuple[Any, BaseException | None, list[HttpRequest]]:
    transport = FakeTransport(answers(row))
    provider = BitbucketProvider(
        transport, row.get("token", TOKEN), row.get("baseUrl", "https://api.bitbucket.org/2.0"), sleep=lambda _: None
    )
    try:
        return getattr(provider, METHODS[row["call"]])(*row["args"]), None, transport.requests
    except GitError as error:
        return None, error, transport.requests


def sent(request: HttpRequest) -> dict[str, Any]:
    headers = {
        name: value for name, value in request.headers.items() if name in ("Accept", "Authorization", "Content-Type")
    }
    return {
        "method": request.method,
        "url": request.url,
        "headers": headers,
        "json": None if request.body is None else json.loads(request.body),
    }


def php_result(row: dict[str, Any]) -> Any:
    """PHP's answer, with the one value it can give that the contract has no type for."""
    result = copy.deepcopy(row["result"])
    if row["call"] == "compare":
        # strtok() gives false for a message with no text; the contract says a string.
        for commit in result["commits"]:
            if commit["subject"] is False:
                commit["subject"] = ""
    return result


def test_the_reference_is_the_expected_size() -> None:
    assert len(ROWS) == 306
    assert len(REFERENCE["baseUrls"]) == 55
    assert len(REFERENCE["_source"]) == 40
    assert REFERENCE["_fancyGit"] == "v0.5.1"


@pytest.mark.parametrize("row", ROWS, ids=lambda row: f"{row['call']}")
def test_the_same_requests_and_answers_as_php(row: dict[str, Any]) -> None:
    result, error, requests = replay(row)

    assert [sent(request) for request in requests] == row["requests"]
    if "result" in row:
        assert error is None
        assert result == php_result(row)
    elif row["error"]["class"] == "GitException":
        assert isinstance(error, GitError)
        assert error.code.value == row["error"]["code"]
        assert error.exit_code == row["error"]["exitCode"]
        assert error.message == row["error"]["message"]
    else:
        # PHP lets a JsonException escape for a 2xx body that is not JSON.
        assert row["error"] == {"class": "JsonException", "message": "Syntax error"}
        assert isinstance(error, GitError)
        assert error.code.value == "unknown"
        assert "not with a JSON object" in error.message


@pytest.mark.parametrize("case", REFERENCE["baseUrls"], ids=lambda case: repr(case["url"]))
def test_base_urls_are_accepted_and_refused_as_in_php(case: dict[str, Any]) -> None:
    """The words of a refusal are fancy-git-core's here, so only its code is compared."""
    if "result" in case:
        assert BitbucketProvider(FakeTransport(), None, case["url"])._base_url == case["result"]
        return
    with pytest.raises(GitError) as caught:
        BitbucketProvider(FakeTransport(), None, case["url"])
    assert caught.value.code.value == case["refused"]
    if case["url"].strip():
        assert case["url"].strip() not in caught.value.message


def test_the_rows_where_the_port_departs_from_php_are_the_known_ones() -> None:
    departures = []
    for row in ROWS:
        _, error, _ = replay(row)
        if "error" in row and (
            row["error"]["class"] != "GitException" or error is None or error.message != row["error"]["message"]
        ):
            departures.append(row["error"]["message"])
        if row["call"] == "compare" and "result" in row:
            departures += [c["subject"] for c in row["result"]["commits"] if c["subject"] is False]
    assert sorted(map(str, departures)) == sorted(["Syntax error", "Syntax error", "False", "False"])
