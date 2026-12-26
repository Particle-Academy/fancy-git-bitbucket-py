"""What pip knows about the installed package."""

from __future__ import annotations

import importlib.metadata

import fancy_git_bitbucket


def test_the_version_is_the_installed_one() -> None:
    assert fancy_git_bitbucket.__version__ == importlib.metadata.version("fancy-git-bitbucket")


def test_the_only_requirement_is_the_published_core() -> None:
    assert importlib.metadata.requires("fancy-git-bitbucket") == ["fancy-git-core<2.0,>=0.1.0"]
    assert importlib.metadata.version("fancy-git-core")
