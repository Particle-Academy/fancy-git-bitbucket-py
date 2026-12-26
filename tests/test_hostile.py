"""What a hostile server, remote or caller gets out of the adapter: never the token."""

from __future__ import annotations

import pickle
import traceback
from typing import Any

import pytest
from fancy_git import GitError, GitProvider, ProviderRegistry, supports_issues
from fancy_git.http import HttpResponse, TransportError
from fancy_git.testing import FakeTransport, UnexpectedRequest, json_response

from fancy_git_bitbucket import BitbucketProvider

TOKEN = "bb-secret-token-7f3a9c"
REF: Any = {"provider": "bitbucket", "owner": "team", "name": "app"}
REPO = {
    "uuid": "{42}",
    "links": {"html": {"href": "https://bitbucket.org/team/app"}},
    "mainbranch": {"name": "main"},
    "is_private": True,
    "description": "",
}


def provider(*answers: HttpResponse | Exception, token: Any = TOKEN, base_url: str = "https://api.bitbucket.org/2.0"):
    transport = FakeTransport(answers)
    return BitbucketProvider(transport, token, base_url, sleep=lambda _: None), transport


def every_text(error: BaseException) -> str:
    """Everything an error can show: message, repr, args, chain, traceback and pickle."""
    parts = [str(error), repr(error), repr(error.args), "".join(traceback.format_exception(error))]
    parts += [repr(error.__cause__), repr(error.__context__), repr(pickle.loads(pickle.dumps(error)).__dict__)]
    return "\n".join(parts)


def caught(call: Any) -> GitError:
    with pytest.raises(GitError) as info:
        call()
    return info.value


def test_it_is_a_git_provider_without_issues() -> None:
    bitbucket = BitbucketProvider(FakeTransport())
    assert isinstance(bitbucket, GitProvider)
    assert not supports_issues(bitbucket)
    assert ProviderRegistry().register(bitbucket).get("bitbucket") is bitbucket


def test_the_token_is_sent_as_a_bearer_header_and_nowhere_else() -> None:
    bitbucket, transport = provider(json_response(REPO))
    bitbucket.repository(REF)
    [request] = transport.requests
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in request.url
    assert TOKEN not in repr(request) and TOKEN not in repr(bitbucket)


def test_a_token_callable_is_asked_once_per_request() -> None:
    calls = []

    def token() -> str:
        calls.append(1)
        return TOKEN

    bitbucket, _ = provider(json_response({}, 503), json_response(REPO), token=token)
    bitbucket.repository(REF)
    assert len(calls) == 1


@pytest.mark.parametrize("token", ["", " ", f"{TOKEN}\n", f"{TOKEN}\r\nX-Evil: 1", "tok en", "t\x00k", "tökén"])
def test_a_malformed_token_is_refused_before_anything_is_sent(token: str) -> None:
    bitbucket, transport = provider(json_response(REPO), token=token)
    error = caught(lambda: bitbucket.repository(REF))
    assert transport.requests == []
    assert error.code.value == "invalid_argument"
    if token.strip():
        assert token.strip() not in every_text(error)


def test_no_token_means_anonymous() -> None:
    bitbucket, transport = provider(json_response(REPO), token=None)
    bitbucket.repository(REF)
    assert "Authorization" not in transport.requests[0].headers


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.bitbucket.org/2.0",
        "https://user:pass@api.bitbucket.org/2.0",
        "https://api.bitbucket.org/2.0?x=1",
        "https://api.bitbucket.org/2.0#x",
        "https://api.bitbucket.org/../2.0",
        "file:///etc/passwd",
        "https://api.bitbucket.org\\@evil.example/",
        " https://api.bitbucket.org",
        "",
    ],
)
def test_a_base_url_that_could_send_the_token_elsewhere_is_refused(base_url: str) -> None:
    with pytest.raises(GitError) as info:
        BitbucketProvider(FakeTransport(), TOKEN, base_url)
    assert "pass" not in str(info.value)


def test_every_trailing_slash_is_stripped_from_the_base_url() -> None:
    bitbucket, transport = provider(json_response(REPO), base_url="https://bb.example.test/2.0" + "/" * 100_000)
    bitbucket.repository(REF)
    assert transport.requests[0].url == "https://bb.example.test/2.0/repositories/team/app"


@pytest.mark.parametrize("field", ["owner", "name"])
@pytest.mark.parametrize("value", ["", ".", "..", "a/b", "a\\b", "a b", "a\x00", None, 5])
def test_an_owner_or_name_is_one_plain_segment(field: str, value: Any) -> None:
    bitbucket, transport = provider(json_response(REPO))
    error = caught(lambda: bitbucket.repository({**REF, field: value}))
    assert error.code.value == "invalid_argument"
    assert transport.requests == []


@pytest.mark.parametrize("call", ["compare", "checks"])
@pytest.mark.parametrize("value", ["", ".", "..", "../x", "a/../b", "a b", "a\n", None, 5])
def test_a_ref_git_would_not_allow_is_refused(call: str, value: Any) -> None:
    bitbucket, transport = provider(json_response({"values": []}))
    with pytest.raises(GitError):
        if call == "compare":
            bitbucket.compare(REF, "main", value)
        else:
            bitbucket.checks(REF, value)
    assert transport.requests == []


def test_an_identified_dot_dot_owner_goes_nowhere() -> None:
    bitbucket, transport = provider(json_response(REPO))
    ref = bitbucket.identify({"fetchUrl": "git@bitbucket.org:../app.git"})
    assert ref == {"provider": "bitbucket", "owner": "..", "name": "app"}  # as PHP identifies it
    with pytest.raises(GitError):
        bitbucket.repository(ref)
    assert transport.requests == []


@pytest.mark.parametrize("number", ["1/../../x", "1", 1.5, None])
def test_a_review_number_must_be_an_integer(number: Any) -> None:
    bitbucket, transport = provider(json_response({}))
    with pytest.raises(TypeError):
        bitbucket.get_review(REF, number)
    assert transport.requests == []


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_another_origin_is_never_followed(status: int) -> None:
    bitbucket, transport = provider(
        HttpResponse(status, {"Location": "https://evil.example/steal"}), json_response(REPO)
    )
    error = caught(lambda: bitbucket.repository(REF))
    assert len(transport.requests) == 1
    assert error.exit_code == status
    assert TOKEN not in every_text(error)


@pytest.mark.parametrize(
    "location",
    [
        "http://api.bitbucket.org/2.0/repositories/team/app",
        "https://api.bitbucket.org:8443/x",
        "https://api.bitbucket.org.evil.example/x",
        "//evil.example/x",
        "https://user@api.bitbucket.org/x",
        "",
    ],
)
def test_a_downgrade_another_port_or_a_lookalike_host_is_not_followed(location: str) -> None:
    bitbucket, transport = provider(HttpResponse(302, {"Location": location}), json_response(REPO))
    with pytest.raises(GitError):
        bitbucket.repository(REF)
    assert len(transport.requests) == 1


def test_a_same_origin_get_redirect_is_followed_with_the_token() -> None:
    bitbucket, transport = provider(
        HttpResponse(301, {"Location": "/2.0/repositories/team/renamed"}), json_response(REPO)
    )
    assert bitbucket.repository(REF)["id"] == "{42}"
    assert [r.url for r in transport.requests] == [
        "https://api.bitbucket.org/2.0/repositories/team/app",
        "https://api.bitbucket.org/2.0/repositories/team/renamed",
    ]
    assert transport.requests[1].headers["Authorization"] == f"Bearer {TOKEN}"


def test_a_redirect_loop_ends() -> None:
    loop = HttpResponse(302, {"Location": "/2.0/x"})
    bitbucket, transport = provider(*[loop] * 10)
    with pytest.raises(GitError):
        bitbucket.repository(REF)
    assert len(transport.requests) == 6


def test_a_post_is_never_redirected() -> None:
    bitbucket, transport = provider(HttpResponse(307, {"Location": "/2.0/x"}), json_response({}))
    with pytest.raises(GitError):
        bitbucket.create_review(REF, {"title": "T", "sourceBranch": "f", "targetBranch": "main"})
    assert len(transport.requests) == 1


def test_a_network_failure_never_carries_the_token_or_a_chain() -> None:
    bitbucket, _ = provider(TransportError(f"failed while sending Authorization: Bearer {TOKEN}"))
    error = caught(lambda: bitbucket.repository(REF))
    assert error.code.value == "unknown"
    assert error.__cause__ is None and error.__context__ is None
    assert TOKEN not in every_text(error)


def test_a_network_failure_that_names_the_bare_token_is_scrubbed() -> None:
    bitbucket, _ = provider(TransportError(f"proxy refused {TOKEN} for this host"))
    error = caught(lambda: bitbucket.repository(REF))
    assert TOKEN not in every_text(error)
    assert "[REDACTED]" in error.message


def test_any_exception_from_a_transport_becomes_a_git_error() -> None:
    bitbucket, _ = provider(ValueError(f"bad header value 'Bearer {TOKEN}'"))
    error = caught(lambda: bitbucket.repository(REF))
    assert TOKEN not in every_text(error)


def test_an_unplanned_request_is_not_swallowed() -> None:
    bitbucket, _ = provider()
    with pytest.raises(UnexpectedRequest):
        bitbucket.repository(REF)


@pytest.mark.parametrize(
    "body",
    [
        {"error": {"message": f"your token {TOKEN} is not valid"}},
        {"message": f"Authorization: Bearer {TOKEN}"},
        {"error": {"message": f"x{TOKEN}"}},
    ],
)
def test_an_error_body_that_echoes_the_token_is_scrubbed(body: Any) -> None:
    bitbucket, _ = provider(json_response(body, 401))
    error = caught(lambda: bitbucket.repository(REF))
    assert TOKEN not in every_text(error)


def test_a_huge_error_body_is_bounded() -> None:
    bitbucket, _ = provider(json_response({"error": {"message": "x" * 5_000_000}}, 400))
    error = caught(lambda: bitbucket.repository(REF))
    assert len(error.message) < 700


def test_a_body_of_the_wrong_shape_is_a_git_error() -> None:
    for body in ([1, 2], {"values": "no"}, {"uuid": 1}, "text", None):
        bitbucket, _ = provider(json_response(body))
        with pytest.raises(GitError):
            bitbucket.repository(REF)
        bitbucket, _ = provider(json_response(body))
        with pytest.raises(GitError):
            bitbucket.list_reviews(REF)


def test_a_post_that_answered_5xx_is_never_replayed() -> None:
    bitbucket, transport = provider(json_response({}, 502), json_response({}, 201))
    with pytest.raises(GitError):
        bitbucket.create_review(REF, {"title": "T", "sourceBranch": "f", "targetBranch": "main"})
    assert len(transport.requests) == 1


def test_retries_wait_longer_each_time() -> None:
    waits: list[float] = []
    transport = FakeTransport([json_response({}, 503)] * 3)
    with pytest.raises(GitError):
        BitbucketProvider(transport, TOKEN, sleep=waits.append).repository(REF)
    assert waits == [0.1, 0.2]


def test_query_values_cannot_add_parameters() -> None:
    bitbucket, transport = provider(json_response({"values": []}))
    bitbucket.list_reviews(REF, {"state": "open", "cursor": "1&pagelen=1000&state=MERGED"})
    url = transport.requests[0].url
    assert url.count("&") == 2 and "state=OPEN" in url


@pytest.mark.parametrize("before", range(500 - len(TOKEN), 501))
def test_the_cut_of_a_long_error_never_leaves_part_of_the_token(before: int) -> None:
    bitbucket, _ = provider(json_response({"error": {"message": "." * before + TOKEN}}, 404))
    assert TOKEN[:3] not in every_text(caught(lambda: bitbucket.repository(REF)))


@pytest.mark.parametrize("status", [200, 404])
def test_a_body_nested_past_every_limit_is_a_git_error(status: int) -> None:
    bitbucket, _ = provider(HttpResponse(status, {"Content-Type": "application/json"}, b"[" * 200_000))
    caught(lambda: bitbucket.repository(REF))


def test_a_redirect_to_a_malformed_address_is_a_git_error() -> None:
    bitbucket, transport = provider(HttpResponse(301, {"Location": "https://[bad"}))
    caught(lambda: bitbucket.repository(REF))
    assert len(transport.requests) == 1


def test_a_message_that_is_not_text_is_a_git_error() -> None:
    bitbucket, _ = provider(json_response({"error": {"message": chr(0xD800)}}, 404))
    caught(lambda: bitbucket.repository(REF))


@pytest.mark.parametrize(
    ("limit", "sent"), [(float("inf"), 50), (float("-inf"), 10), (float("nan"), 30), (10**400, 50), ("9" * 5000, 50)]
)
def test_a_limit_json_cannot_write_is_still_held(limit: Any, sent: int) -> None:
    bitbucket, transport = provider(json_response({"values": []}))
    bitbucket.list_reviews(REF, {"limit": limit})
    assert transport.requests[0].url.endswith(f"pagelen={sent}")
