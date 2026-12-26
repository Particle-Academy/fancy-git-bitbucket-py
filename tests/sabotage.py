"""Mutation sweep: break one rule at a time and require the suite to notice.

A mutation that SURVIVES (the suite still passes) is a gap in the suite. Many
of these are what the PHP or Node adapter does, or what plain Python does,
which is where a port drifts when nobody is looking.

    python tests/sabotage.py

Each file is restored in a `finally`. The suite's output goes to a file and the
verdict is read from the exit code, never through a pipe.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "fancy_git_bitbucket"

# (name, file, find, replace). `find` must occur exactly once.
MUTATIONS = [
    (
        "an owner may hold a slash or a space",
        "provider.py",
        'or re.search(r"[/\\\\\\x00-\\x20\\x7F]", value):',
        "or False:",
    ),
    ("an empty owner is sent", "provider.py", 'value in ("", ".", "..")', 'value in (".", "..")'),
    (
        "a ref may have a dot component",
        "provider.py",
        'if parts == [""] or "." in parts or ".." in parts or',
        'if value in ("", ".", "..") or',
    ),
    ("a ref may hold a space", "provider.py", ' or re.search(r"[\\x00-\\x20\\x7F]", value):', ":"),
    ("a malformed token is sent", "provider.py", 'require_token(token, "Bitbucket")', "pass"),
    (
        "an owner of .. is sent as it is",
        "provider.py",
        "f\"{_segment(ref, 'owner', 'owner (workspace)')}/",
        "f\"{ref['owner']}/",
    ),
    ("a revision of .. is sent as it is", "provider.py", "_revision(revision, 'revision')", "revision"),
    ("a head of .. is sent as it is", "provider.py", "_revision(head, 'head')", "head"),
    ("a base is not checked", "provider.py", '        _revision(base, "base")\n', ""),
    ("a review number may be any text", "provider.py", "operator.index(number)", "number"),
    (
        "a redirect to another origin is followed",
        "provider.py",
        "same_origin = origin_of(target) is not None and origin_of(target) == origin_of(self._base_url)",
        "same_origin = True",
    ),
    (
        "a POST is redirected",
        "provider.py",
        'if request.method != "GET" or status not in _REDIRECTS or not same_origin:',
        "if status not in _REDIRECTS or not same_origin:",
    ),
    ("redirects never end", "provider.py", "if redirects > _MAX_REDIRECTS:", "if False:"),
    ("a 3xx is read as a success", "provider.py", "if 300 <= status <= 399 and status != 304:", "if False:"),
    (
        "a POST is retried",
        "provider.py",
        'if request.method != "GET" or not 500 <= status <= 599 or attempt >= self.GET_RETRIES:',
        "if not 500 <= status <= 599 or attempt >= self.GET_RETRIES:",
    ),
    ("retries never end", "provider.py", "or attempt >= self.GET_RETRIES:", "or False:"),
    ("one retry too many", "provider.py", "or attempt >= self.GET_RETRIES:", "or attempt > self.GET_RETRIES:"),
    (
        "an error body may echo the token",
        "provider.py",
        '" ", scrub(message, token)).encode(',
        '" ", message).encode(',
    ),
    (
        "a transport failure may echo the token",
        "provider.py",
        "failure = scrub(str(error) or type(error).__name__, token)",
        "failure = str(error) or type(error).__name__",
    ),
    (
        "a transport failure is chained",
        "provider.py",
        "failure = scrub(str(error) or type(error).__name__, token)",
        "raise GitError(GitErrorCode.UNKNOWN, scrub(str(error), token))",
    ),
    ("the error message is not bounded", "provider.py", "if len(line) > 500 else", "if False else"),
    (
        "the error message is bounded in characters, not bytes",
        "provider.py",
        'return line[:500].decode(errors="replace") + "..." if len(line) > 500 else line.decode()',
        'return line.decode()[:500] + "..." if len(line.decode()) > 500 else line.decode()',
    ),
    (
        "control characters stay in the message",
        "provider.py",
        'line = re.sub(r"[\\x00-\\x1F\\x7F]+", " ", scrub(message, token))',
        "line = scrub(message, token)",
    ),
    (
        "the top-level message wins over the nested one",
        "provider.py",
        'if isinstance(nested, dict) and isinstance(nested.get("message"), str):',
        "if False:",
    ),
    (
        "an empty reason phrase stays empty",
        "provider.py",
        'message = "no reason given" if _falsy(response.reason) else response.reason',
        "message = response.reason",
    ),
    (
        "a falsy description of '0' is kept, as Node does",
        "provider.py",
        'return value is None or value is False or value == 0 or value in ("", "0") or value in ({}, [])',
        'return value is None or value is False or value == 0 or value == "" or value in ({}, [])',
    ),
    (
        "the subject is the text before the first newline, as Node does",
        "provider.py",
        'return message.lstrip("\\n").split("\\n", 1)[0]',
        'return message.split("\\n", 1)[0]',
    ),
    (
        "the cursor is the whole query of next",
        "provider.py",
        "page = [value] if bracket else value",
        "page = urlsplit(next_url).query",
    ),
    (
        "the first page value wins",
        "provider.py",
        "page = [value] if bracket else value",
        "page = page if isinstance(page, str) else ([value] if bracket else value)",
    ),
    (
        "an empty cursor is passed on",
        "provider.py",
        'return page if isinstance(page, str) and page != "" else None',
        "return page if isinstance(page, str) else None",
    ),
    ("no state lists the open ones", "provider.py", '"OPEN")] if given else _ALL_STATES', '"OPEN")]'),
    ("superseded reviews are left out", "provider.py", '"DECLINED", "SUPERSEDED"]', '"DECLINED"]'),
    (
        "only the first state is sent",
        "provider.py",
        "in given if isinstance(given, list)",
        "in given[:1] if isinstance(given, list)",
    ),
    ("closed reads DECLINED no more", "provider.py", '"closed": "DECLINED"', '"closed": "CLOSED"'),
    (
        "the default page size is not 30",
        "provider.py",
        "_DEFAULT_PAGE_LENGTH = 30",
        "_DEFAULT_PAGE_LENGTH = 50",
    ),
    (
        "a query value is form-encoded",
        "provider.py",
        "pairs.append(f\"{quote(key, safe='')}={quote(text, safe='')}\")",
        "pairs.append(f\"{quote(key, safe='')}={quote(text, safe='').replace('%20', '+')}\")",
    ),
    (
        "a query value can add a parameter",
        "provider.py",
        "pairs.append(f\"{quote(key, safe='')}={quote(text, safe='')}\")",
        'pairs.append(f"{key}={text}")',
    ),
    (
        "the default branch is not main",
        "provider.py",
        '_coalesce(_dig(data, "mainbranch", "name"), "main")',
        '_dig(data, "mainbranch", "name")',
    ),
    (
        "a parent without a hash fails the comparison",
        "provider.py",
        'for parent in commit["parents"] if "hash" in parent]',
        'for parent in commit["parents"]]',
    ),
    (
        "a status with an empty name keeps it",
        "provider.py",
        'status["key"] if _falsy(status.get("name")) else status["name"]',
        'status.get("name") or status["key"]',
    ),
    (
        "an unknown author is null",
        "provider.py",
        '_coalesce(_dig(item, "author", "display_name"), "unknown")',
        '_dig(item, "author", "display_name")',
    ),
    (
        "Content-Type is sent on a GET",
        "provider.py",
        '        if body is not None:\n            headers["Content-Type"] = "application/json"\n            payload',
        '        headers["Content-Type"] = "application/json"\n        if body is not None:\n            payload',
    ),
    (
        "a body that is not a JSON object is returned",
        "provider.py",
        "        if decoded is None:\n            raise GitError(",
        "        if False:\n            raise GitError(",
    ),
    ("a boolean limit is a number", "provider.py", "if isinstance(limit, bool) or not", "if not"),
    ("a NaN limit is a number", "provider.py", "int | float) or limit != limit:", "int | float):"),
    (
        "a numeric string is not a number",
        "provider.py",
        'if isinstance(limit, str) and re.fullmatch(r"-?[0-9]+", limit):',
        "if False:",
    ),
    (
        "a limit is read from the start of a text",
        "provider.py",
        're.fullmatch(r"-?[0-9]+", limit):\n        limit = float(limit)',
        're.match(r"-?[0-9]+", limit):\n        limit = float(re.match(r"-?[0-9]+", limit)[0])',
    ),
    ("a draft opens ready to merge", "provider.py", 'if input.get("draft") is True:', "if False:"),
    ("any draft value opens a draft", "provider.py", 'if input.get("draft") is True:', 'if input.get("draft"):'),
    ("a draft reads as open", "provider.py", 'item.get("draft") is True', "False"),
    ("any draft value reads as a draft", "provider.py", 'item.get("draft") is True', 'item.get("draft")'),
    ("a closed draft reads as a draft", "provider.py", 'state == "open" and item', "item"),
    ("a limit has no most", "provider.py", "min(_MAX_PAGE_LENGTH, limit)", "limit"),
    (
        "a limit has no least",
        "provider.py",
        "int(max(_MIN_PAGE_LENGTH, min(_MAX_PAGE_LENGTH, limit)))",
        "int(min(_MAX_PAGE_LENGTH, limit))",
    ),
    ("pagelen may go to the general 100", "provider.py", "_MAX_PAGE_LENGTH = 50", "_MAX_PAGE_LENGTH = 100"),
    ("the base URL is not checked", "provider.py", 'require_base_url(base_url, "Bitbucket")', "base_url"),
]


def run_suite() -> int:
    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as log:
        path = log.name
    with open(path, "w", encoding="utf-8") as out:
        code = subprocess.call(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
    os.unlink(path)
    return code


def main() -> int:
    if run_suite() != 0:
        print("The unmutated suite fails; fix that before reading any mutation result.")
        return 1
    survived = []
    for name, file, find, replace in MUTATIONS:
        target = SRC / file
        original = target.read_bytes()
        source = original.decode("utf-8")
        if source.count(find) != 1:
            print(f"STALE  {name}: the text to mutate occurs {source.count(find)} times in {file}")
            survived.append(name)
            continue
        try:
            target.write_bytes(source.replace(find, replace).encode("utf-8"))
            code = run_suite()
        finally:
            target.write_bytes(original)
        # 1 is "tests failed". Anything else (a collection error) proves nothing.
        caught = code == 1
        print(f"{'caught' if caught else f'SURVIVED ({code})':8} {name}", flush=True)
        if not caught:
            survived.append(name)
    print(f"\n{len(MUTATIONS) - len(survived)} of {len(MUTATIONS)} mutations caught")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
