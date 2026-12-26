"""The Bitbucket Cloud adapter for fancy-git."""

from __future__ import annotations

import json
import operator
import re
import time
from collections.abc import Callable, Mapping
from typing import Any, Final, Literal, cast
from urllib.parse import parse_qsl, quote, urljoin, urlsplit

from fancy_git import (
    CheckState,
    CheckSummary,
    ComparedCommit,
    Comparison,
    CreateReviewInput,
    GitError,
    GitErrorCode,
    GitRemote,
    HostedRepository,
    ProviderRepositoryRef,
    Review,
    ReviewDetails,
    ReviewPage,
    ReviewQuery,
    ReviewState,
)
from fancy_git.http import (
    HttpRequest,
    HttpResponse,
    HttpTransport,
    UrllibTransport,
    origin_of,
    path_segment,
    require_base_url,
    require_token,
    scrub,
)

DEFAULT_BASE_URL: Final = "https://api.bitbucket.org/2.0"

TokenSource = str | Callable[[], str] | None

_REMOTE = re.compile(r"^(?:https?://|ssh://git@|git@)([^/:]+)[:/]([^/]+)/([^/]+?)(?:\.git)?$")
_REDIRECTS = (301, 302, 303, 307, 308)
_MAX_REDIRECTS = 5
_DEFAULT_PAGE_LENGTH = 30
# Bitbucket documents 10 as the least `pagelen` and 100 as the most, over all its lists.
_MIN_PAGE_LENGTH = 10
# The pull request list takes less than the general 100: it answers 400 "Invalid pagelen" above 50.
_MAX_PAGE_LENGTH = 50
# Every state of a pull request. Bitbucket lists only OPEN ones when it is given none.
_ALL_STATES = ["OPEN", "MERGED", "DECLINED", "SUPERSEDED"]


class BitbucketProvider:
    """`GitProvider` for Bitbucket Cloud. Issues are not part of it, as in PHP and Node.

    `transport` sends the requests (`UrllibTransport()` when left out). `token` is
    a string, a callable returning one (called once per request), or None for
    anonymous access. `sleep` waits between retries; tests pass a no-op.
    """

    #: How many times a GET that answered 5xx is sent again. Never a POST.
    GET_RETRIES: Final = 2
    #: The wait before retry n is n times this, in seconds.
    RETRY_DELAY: Final = 0.1

    def __init__(
        self,
        transport: HttpTransport | None = None,
        token: TokenSource = None,
        base_url: str = DEFAULT_BASE_URL,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._transport: HttpTransport = UrllibTransport() if transport is None else transport
        self._token = token
        self._base_url = require_base_url(base_url, "Bitbucket")
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"BitbucketProvider(base_url={self._base_url!r})"

    @property
    def kind(self) -> Literal["bitbucket"]:
        return "bitbucket"

    def identify(self, remote: GitRemote) -> ProviderRepositoryRef | None:
        match = _REMOTE.match(remote["fetchUrl"])
        if match is None or match[1] != "bitbucket.org":
            return None
        return {"provider": "bitbucket", "owner": match[2], "name": match[3]}

    def repository(self, ref: ProviderRepositoryRef) -> HostedRepository:
        data, what = self._request("GET", f"/repositories/{self._key(ref)}")
        try:
            return {
                "provider": "bitbucket",
                "owner": ref["owner"],
                "name": ref["name"],
                "id": data["uuid"],
                "webUrl": data["links"]["html"]["href"],
                "defaultBranch": _coalesce(_dig(data, "mainbranch", "name"), "main"),
                "private": data["is_private"],
                "description": None if _falsy(data.get("description")) else data["description"],
            }
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def list_reviews(self, ref: ProviderRepositoryRef, query: ReviewQuery | None = None) -> ReviewPage:
        query = query or {}
        given = query.get("state")
        states = [{"merged": "MERGED", "closed": "DECLINED"}.get(given, "OPEN")] if given else _ALL_STATES
        params = {
            "state": states,
            "page": _coalesce(query.get("cursor"), 1),
            "pagelen": _page_length(query.get("limit")),
        }
        data, what = self._request("GET", f"/repositories/{self._key(ref)}/pullrequests", params)
        try:
            return {
                "items": [_review(item) for item in data["values"]],
                "nextCursor": _next_page(data.get("next")),
                "total": data.get("size"),
            }
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def get_review(self, ref: ProviderRepositoryRef, number: int) -> ReviewDetails:
        data, what = self._request("GET", f"/repositories/{self._key(ref)}/pullrequests/{operator.index(number)}")
        try:
            details = {
                **_review(data),
                "body": None if _falsy(data.get("description")) else data["description"],
                "createdAt": data["created_on"],
                "updatedAt": data["updated_on"],
            }
            return cast(ReviewDetails, details)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def create_review(self, ref: ProviderRepositoryRef, input: CreateReviewInput) -> Review:
        body: dict[str, Any] = {
            "title": input["title"],
            "description": input.get("body"),
            "source": {"branch": {"name": input["sourceBranch"]}},
            "destination": {"branch": {"name": input["targetBranch"]}},
        }
        if input.get("draft") is True:
            body["draft"] = True
        data, what = self._request("POST", f"/repositories/{self._key(ref)}/pullrequests", body=body)
        try:
            return _review(data)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def compare(self, ref: ProviderRepositoryRef, base: str, head: str) -> Comparison:
        _revision(base, "base")
        path = f"/repositories/{self._key(ref)}/commits/{_revision(head, 'head')}"
        data, what = self._request("GET", path, {"exclude": base})
        try:
            commits: list[ComparedCommit] = [
                {
                    "id": commit["hash"],
                    "shortId": commit["hash"][:7],
                    "parents": [parent["hash"] for parent in commit["parents"] if "hash" in parent],
                    "authorName": _coalesce(_dig(commit, "author", "raw"), "unknown"),
                    "authorEmail": "",
                    "authoredAt": commit["date"],
                    "subject": _first_line(commit["message"]),
                }
                for commit in data["values"]
            ]
            return {"aheadBy": len(data["values"]), "behindBy": 0, "commits": commits}
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def checks(self, ref: ProviderRepositoryRef, revision: str) -> list[CheckSummary]:
        path = f"/repositories/{self._key(ref)}/commit/{_revision(revision, 'revision')}/statuses"
        data, what = self._request("GET", path)
        try:
            return [
                {
                    "id": status["key"],
                    "name": status["key"] if _falsy(status.get("name")) else status["name"],
                    "state": _CHECK_STATES.get(status["state"], "failed"),
                    "webUrl": status.get("url"),
                    "startedAt": status.get("created_on"),
                    "completedAt": status.get("updated_on"),
                }
                for status in data["values"]
            ]
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    # ------------------------------------------------------------- plumbing

    def _key(self, ref: ProviderRepositoryRef) -> str:
        return f"{_segment(ref, 'owner', 'owner (workspace)')}/{_segment(ref, 'name', 'repository name')}"

    def _request(
        self, method: str, path: str, query: Mapping[str, Any] | None = None, body: Any = None
    ) -> tuple[dict[str, Any], str]:
        """One request, its JSON object, and the "METHOD /path" its errors name.

        A GET that answers 5xx is retried, at most GET_RETRIES times; a POST is
        never replayed, because Bitbucket may already hold what it created. A GET
        may follow a redirect on the same origin; anything else is refused, so the
        credential never leaves the base URL's host.
        """
        token = self._token() if callable(self._token) else self._token
        if token is not None:
            require_token(token, "Bitbucket")
        what = f"{method} {path}"
        headers = {"Accept": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body, separators=(",", ":")).encode()
        url = self._base_url + path + (f"?{_build_query(query)}" if query else "")

        response = self._send(HttpRequest(method, url, headers, payload), what, token)
        status = response.status
        if status >= 400:
            message = f"Bitbucket answered {what} with {status}: {_error_message(response, token)}"
            raise GitError(_error_code(status), scrub(message, token), status)
        decoded = _json_object(response.body)
        if decoded is None:
            raise GitError(
                GitErrorCode.UNKNOWN, f"Bitbucket answered {what} with {status}, and not with a JSON object."
            )
        return decoded, what

    def _send(self, request: HttpRequest, what: str, token: str | None) -> HttpResponse:
        redirects = 0
        attempt = 0
        while True:
            failure = None
            try:
                response = self._transport.send(request)
            except Exception as error:
                # Its message only. The exception may hold the request, and the
                # GitError is raised below, outside this handler, so nothing chains.
                failure = scrub(str(error) or type(error).__name__, token)
            if failure is not None:
                raise GitError(GitErrorCode.UNKNOWN, f"Bitbucket request {what} could not be completed: {failure}")

            status = response.status
            if 300 <= status <= 399 and status != 304:
                target = _target(request.url, response.header("Location"))
                same_origin = origin_of(target) is not None and origin_of(target) == origin_of(self._base_url)
                if request.method != "GET" or status not in _REDIRECTS or not same_origin:
                    raise GitError(
                        GitErrorCode.UNKNOWN,
                        f"Bitbucket answered {what} with {status}, a redirect this adapter does not follow: "
                        "only a GET on the same origin is followed, so the credential stays with the base URL.",
                        status,
                    )
                redirects += 1
                if redirects > _MAX_REDIRECTS:
                    raise GitError(GitErrorCode.UNKNOWN, f"Bitbucket answered {what} with too many redirects.", status)
                request = HttpRequest(request.method, target, request.headers, request.body)
                continue
            if request.method != "GET" or not 500 <= status <= 599 or attempt >= self.GET_RETRIES:
                return response
            attempt += 1
            self._sleep(self.RETRY_DELAY * attempt)


# --------------------------------------------------------------- paths


def _page_length(limit: object) -> int:
    """The `pagelen` for a list call, held to what Bitbucket accepts.

    A whole number written as a string counts as a number, because a limit often
    comes from a query string; anything else that is not a number is the default.
    """
    if isinstance(limit, str) and re.fullmatch(r"-?[0-9]+", limit):
        limit = float(limit)
    if isinstance(limit, bool) or not isinstance(limit, int | float) or limit != limit:
        return _DEFAULT_PAGE_LENGTH
    return int(max(_MIN_PAGE_LENGTH, min(_MAX_PAGE_LENGTH, limit)))


def _segment(ref: ProviderRepositoryRef, key: Literal["owner", "name"], label: str) -> str:
    """An owner or name as one encoded path segment. The value is not echoed: it may hold control characters."""
    value: object = ref.get(key)
    if not isinstance(value, str) or value in ("", ".", "..") or re.search(r"[/\\\x00-\x20\x7F]", value):
        raise GitError(
            GitErrorCode.INVALID_ARGUMENT,
            f'Refusing this Bitbucket {label}: it must be one non-empty path segment, not "." or "..", with no '
            "slash, backslash, whitespace or control character. Nothing was sent.",
        )
    return path_segment(value, label)


def _revision(value: str, label: str) -> str:
    """A ref as one encoded path segment, by the rules git has for a ref name. `feature/x` is fine."""
    parts = value.split("/") if isinstance(value, str) else [""]
    if parts == [""] or "." in parts or ".." in parts or re.search(r"[\x00-\x20\x7F]", value):
        raise GitError(
            GitErrorCode.INVALID_ARGUMENT,
            f'Refusing this {label}: a ref must be non-empty, with no whitespace, control character or "." or ".." '
            "component. Nothing was sent.",
        )
    return path_segment(value, label)


# --------------------------------------------------------------- mapping

_SHAPE_ERRORS = (KeyError, TypeError, AttributeError, IndexError, ValueError)

_CHECK_STATES: dict[str, CheckState] = {"SUCCESSFUL": "passed", "INPROGRESS": "running", "STOPPED": "cancelled"}
_REVIEW_STATES: dict[str, ReviewState] = {"MERGED": "merged", "OPEN": "open"}


def _unrecognised(what: str) -> GitError:
    return GitError(GitErrorCode.UNKNOWN, f"Bitbucket answered {what} with a body this adapter does not recognise.")


def _review(item: Mapping[str, Any]) -> Review:
    state = _REVIEW_STATES.get(item["state"], "closed")
    # A merged or declined pull request can still carry the flag it was opened with.
    if state == "open" and item.get("draft") is True:
        state = "draft"
    return {
        "id": _php_string(item["id"]),
        "number": item["id"],
        "title": item["title"],
        "state": state,
        "webUrl": item["links"]["html"]["href"],
        "sourceBranch": item["source"]["branch"]["name"],
        "targetBranch": item["destination"]["branch"]["name"],
        "author": _coalesce(_dig(item, "author", "display_name"), "unknown"),
    }


def _next_page(next_url: object) -> str | None:
    """The page number in Bitbucket's `next` URL, which is the cursor; None on the last page."""
    if not isinstance(next_url, str) or next_url == "":
        return None
    page: str | list[str] | None = None
    # PHP's parse_str: the last value wins, and `page[]` makes it a list.
    for key, value in parse_qsl(urlsplit(next_url).query, keep_blank_values=True):
        name, bracket, _ = key.partition("[")
        if name == "page":
            page = [value] if bracket else value
    return page if isinstance(page, str) and page != "" else None


def _first_line(message: str) -> str:
    """PHP's `strtok($message, "\\n")`: leading line breaks are skipped. Empty when PHP gives false."""
    return message.lstrip("\n").split("\n", 1)[0]


def _error_code(status: int) -> GitErrorCode:
    """The fancy-git contract code for an HTTP status, the same table every adapter uses."""
    if status in (401, 403):
        return GitErrorCode.AUTH
    if status in (400, 422):
        return GitErrorCode.INVALID_ARGUMENT
    return {
        404: GitErrorCode.NOT_FOUND,
        405: GitErrorCode.UNSUPPORTED,
        409: GitErrorCode.CONFLICT,
        429: GitErrorCode.RATE_LIMITED,
    }.get(status, GitErrorCode.UNKNOWN)


def _error_message(response: HttpResponse, token: str | None) -> str:
    """Bitbucket's error body (`{"type":"error","error":{"message":...}}`): no token, bounded, on one line."""
    message = "no reason given" if _falsy(response.reason) else response.reason
    content = _json_value(response.body)
    if isinstance(content, dict):
        nested = content.get("error")
        if isinstance(nested, dict) and isinstance(nested.get("message"), str):
            message = nested["message"]
        elif isinstance(content.get("message"), str):
            message = content["message"]
    line = re.sub(r"[\x00-\x1F\x7F]+", " ", scrub(message, token)).encode(errors="replace")
    # 500 bytes, as PHP's strlen() and substr() count them.
    return line[:500].decode(errors="replace") + "..." if len(line) > 500 else line.decode()


def _target(url: str, location: str) -> str:
    """Where a redirect leads, or "" when it names no address."""
    try:
        return urljoin(url, location) if location else ""
    except ValueError:
        return ""


def _build_query(query: Mapping[str, Any]) -> str:
    """The query PHP sends (RFC 3986 encoding). A list repeats its name, as Bitbucket wants `state`."""
    pairs = []
    for key, given in query.items():
        for value in given if isinstance(given, list) else [given]:
            if value is None:
                continue
            text = str(int(value)) if isinstance(value, bool) else str(value)
            pairs.append(f"{quote(key, safe='')}={quote(text, safe='')}")
    return "&".join(pairs)


def _json_value(body: bytes) -> Any:
    try:
        return json.loads(body.decode())
    except (ValueError, RecursionError):
        return None


def _json_object(body: bytes) -> dict[str, Any] | None:
    value = _json_value(body)
    return value if isinstance(value, dict) else None


def _dig(data: Any, *keys: str) -> Any:
    """`$data['a']['b']` under `??`: None when any step is missing."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _coalesce(value: Any, default: Any) -> Any:
    return default if value is None else value


def _falsy(value: object) -> bool:
    """PHP's `?:`: null, false, 0, 0.0, "", "0" and an empty array."""
    return value is None or value is False or value == 0 or value in ("", "0") or value in ({}, [])


def _php_string(value: object) -> str:
    """`(string)` for the values an id can be."""
    if isinstance(value, bool):
        return "1" if value else ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
