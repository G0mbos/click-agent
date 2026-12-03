"""Smoke-Test: das Paket ist importierbar und hat eine gültige Version."""

import re

import click_agent


def test_version_is_semver_string() -> None:
    assert isinstance(click_agent.__version__, str)
    assert re.fullmatch(r"\d+\.\d+\.\d+", click_agent.__version__)
