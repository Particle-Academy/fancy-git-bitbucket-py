# Contributing to fancy-git-bitbucket (Python)

Notes for anyone, human or agent, working ON this package's code. How to USE the
package is in [AGENTS.md](./AGENTS.md); what it is, is in [README.md](./README.md).
`CLAUDE.md` is a symlink to this file, so Claude Code reads these notes when it
works in this repo.

The Python twin of `particle-academy/fancy-git-bitbucket` (PHP, the reference)
and `@particle-academy/fancy-git-bitbucket` (Node). Process rules live in the
envelope's `RULES.md` and are not repeated here.

## Where things are

- `src/fancy_git_bitbucket/provider.py`: `BitbucketProvider`, its requests,
  retries, redirects, error messages and the mapping onto fancy-git's contract.
- `scripts/generate_fixtures.php` writes `tests/fixtures/php-reference.json`.

## Commands

```bash
pip install -e . --group dev
python -m pytest
python -m ruff check . && python -m ruff format --check .
python -m mypy
python tests/sabotage.py
```

This installs the published `fancy-git-core`, which is what CI and a consumer get.
Test against that, not a checkout of fancy-git-py.

## Invariants a change must keep

- **PHP is the reference.** Where the Node twin disagrees, follow PHP: the
  `nextCursor` and `total` keys are always present, and `Content-Type` is sent
  only with a body.
- **Never write an expected value of `php-reference.json` by hand or from this
  port.** Add the input to the generator, run it against a PHP checkout with
  `vendor/`, and commit both files:

  ```bash
  php scripts/generate_fixtures.php ../fancy-git-bitbucket-php
  ```

  The file records the PHP commit and the fancy-git version it ran with.
- **The token goes to the API origin and nowhere else.** Only a GET is
  redirected, only within the same origin, at most 5 times.
- **Nothing is chained, and every message is scrubbed.** Errors are raised
  outside `except` blocks; server and network text goes through `scrub()`.

## Where this port leaves PHP, on purpose

Each one is a named row in `tests/test_php_reference.py`, or a test in
`tests/test_hostile.py`.

- A 2xx body that is not JSON is a `GitError`; PHP lets a `JsonException`
  escape.
- A compared commit with an empty message has the subject `""`; PHP's
  `strtok()` gives `false`.
- An empty token is refused. PHP and Node read it as anonymous access; here that is
  `None`, so an unset variable is an error and not a private repository's 404.
- A GET follows a redirect only on the same origin, as in Node.

Where Node differs from PHP, this port has PHP's answer: Node leaves out keys that
are null.

## Mutations

`tests/sabotage.py` applies 56 mutations to the rules that matter (where the
token goes, what errors carry, retries, redirects, pagination and the mapping)
and runs the suite against each. Every one must be caught. Add a mutation with
every new rule.
