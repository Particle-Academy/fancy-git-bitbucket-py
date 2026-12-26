# Changelog

All notable changes to `fancy-git-bitbucket` (the Python twin) are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Pre-1.0: breaking changes land in MINOR releases.** Read this file before
> upgrading a minor.

## [Unreleased]

## [0.1.0] - 2026-12-26

First release.

### Added

- **`BitbucketProvider`**, fancy-git's `GitProvider` for Bitbucket Cloud:
  `identify`, `repository`, `list_reviews`, `get_review`, `create_review`,
  `compare` and `checks`, over an injectable `fancy_git.http` transport.
- **Lists:** `list_reviews` with no `state` lists every state; `open` and `draft` list
  the open ones. `limit` is held to 10 to 50, which is what the pull request list
  accepts; one that is not a number is the default, 30.
- **Drafts:** `create_review` with `"draft": True` opens a draft, and an open pull
  request that is a draft has the state `draft`.
- **Parity as a test:** 361 cases written by running
  `particle-academy/fancy-git-bitbucket` 0.4.0, and a 56-mutation sweep.

### Security

The rules of the PHP and Node adapters:

- The token goes only to the API's own origin: a redirect is followed only for a GET
  on the same origin.
- An owner or name that is not one plain path segment, and a ref git would not allow,
  is refused before a request.
- A base URL must use `https`, with no credentials, query or fragment. Anything else
  raises `invalid_argument` before a request, and the message does not repeat the URL.
- The token is removed from every message, and nothing is chained onto an error. An
  empty or malformed token is refused.

### Dependencies

- **Runtime:** `fancy-git-core` `>=0.1.0,<2.0` (fancy-git's name on PyPI, imported as
  `fancy_git`). Nothing else; the HTTP client is the standard library's.
- **Development:** `pytest`, `ruff` and `mypy`, as in every Python package of the
  kit.
