"""The runbook is a promise: every command and flag in it has to exist."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
import typer

from trinity.cli import app

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8")
COMMANDS = typer.main.get_command(app).commands
# Building blocks of `rebuild`, not jobs of their own.
INSIDE_REBUILD = {"validate", "build-report"}


def _lines() -> list[str]:
    return re.findall(r"^\s*uv run trinity (.+)$", TEXT, re.M)


def _use_cases() -> dict[str, str]:
    """Heading -> body, for every use case of the three agents."""
    out = {}
    for agent in ("Coach", "Dietician", "Doctor"):
        section = re.search(rf"^## {agent}\n(.*?)(?=^## )", TEXT, re.S | re.M).group(1)
        for part in re.split(r"^### ", section, flags=re.M)[1:]:
            title, body = part.split("\n", 1)
            out[f"{agent}: {title}"] = body
    return out


@pytest.mark.parametrize("line", sorted(set(_lines())))
def test_every_command_line_parses(line):
    name, *args = shlex.split(line)
    assert name in COMMANDS, f"`trinity {name}` is not a command"
    # Parses flags and required arguments without running anything.
    COMMANDS[name].make_context(name, args, resilient_parsing=False)


@pytest.mark.parametrize("title,body", _use_cases().items(), ids=list(_use_cases()))
def test_every_use_case_can_be_asked_or_done_by_hand(title, body):
    assert "**Ask:**" in body and "**By hand" in body


def test_every_command_has_a_place_in_the_runbook():
    assert set(COMMANDS) - {ln.split()[0] for ln in _lines()} - INSIDE_REBUILD - {"render-pdf"} == set()


def test_files_the_runbook_points_at_exist():
    for ref in re.findall(r"\]\(([^)#]+)\)", TEXT):
        if not ref.startswith("http"):
            assert (ROOT / "docs" / ref).resolve().exists(), ref
    for ref in re.findall(r"(?:examples|data/fixtures|scripts)/[\w.-]+\.\w+", TEXT):
        assert (ROOT / ref).exists(), ref


def test_versions_agree():
    import tomllib

    import trinity
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert trinity.__version__ == version
    assert f"## {version}" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for doc in (TEXT, (ROOT / "README.md").read_text(encoding="utf-8")):
        assert f"trinity@v{version}" in doc
