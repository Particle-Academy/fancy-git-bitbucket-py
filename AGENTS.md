# Using fancy-git-bitbucket (Python) — guide for agents

How an agent installs and uses this package in a consumer app. What the package
is, is in [README.md](./README.md). Notes for working ON this repo's code are in
[CONTRIBUTING.md](./CONTRIBUTING.md).

## Install

```bash
pip install fancy-git-bitbucket
```

- Python `>=3.11`. Import name: `fancy_git_bitbucket`.
- One dependency, `fancy-git-core` (`>=0.1.0,<2.0`): the PyPI name of fancy-git,
  imported as `fancy_git`. There is no `fancy-git` on PyPI.
- The twins are `particle-academy/fancy-git-bitbucket` (Composer) and
  `@particle-academy/fancy-git-bitbucket` (npm).

## Find it on the Fancy MCP server

Not listed on the Fancy MCP catalog server
(`https://ui.particle.academy/mcp`, MCP id `fancy-ui`) yet; it appears there
once published. Look for it later with `search-backend-packages` (stack
`python`).

## API essentials

- `BitbucketProvider(transport=None, token=None,
  base_url="https://api.bitbucket.org/2.0", *, sleep=time.sleep)`. `token` is a
  string, a callable returning one (asked once per request, for rotating
  credentials), or None for anonymous access. It is sent as
  `Authorization: Bearer`.
- The `GitProvider` methods: `identify(remote)`, `repository(ref)`,
  `list_reviews(ref, query)`, `get_review(ref, number)`,
  `create_review(ref, input)`, `compare(ref, base, head)`,
  `checks(ref, revision)`. Results are the TypedDicts in `fancy_git`, with
  camelCase keys. Issues are not part of this adapter.
- Failures raise `fancy_git.GitError` with `code` (`auth`, `not_found`,
  `rate_limited`, `invalid_argument`, `conflict`, `unsupported`, `unknown`) and
  `exit_code` (the HTTP status, or 0).
- Tests: pass `fancy_git.testing.FakeTransport([...])` and `sleep=lambda _: None`.

## Traps

- `owner` is the workspace slug and `name` the repository slug.
- `list_reviews` with no `state` lists every state; `open` and `draft` list the open
  ones. `limit` is held to 10 to 50 (default 30): the pull request list refuses more.
- `create_review` with `"draft": True` opens a draft, and an open pull request that is
  a draft has the state `draft`.
- `list_reviews` always returns `nextCursor` and `total` (None on the last page
  or when Bitbucket does not say), as the PHP adapter does.
- `checks` reads the commit statuses of one revision, the closest Bitbucket has
  to check runs.
