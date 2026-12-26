"""SPEC-173: a changed app shell needs a version that is not released yet."""

import json
import subprocess
from pathlib import Path

import pytest

from scripts import check_version


def git(cwd: Path, *arguments: str) -> str:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                "-c", "tag.gpgsign=false")
    return subprocess.run(("git", *identity, *arguments), cwd=cwd, capture_output=True, text=True, check=True).stdout


def write_app(root: Path, version: str, script: str = "one") -> None:
    (root / "frontend").mkdir(exist_ok=True)
    manifest = {"version": version, "scripts": ["app.js"], "modules": [], "styles": []}
    (root / "frontend" / "assets.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "frontend" / "app.js").write_text(script, encoding="utf-8")


@pytest.fixture
def clone(tmp_path):
    """A full clone of an origin whose first commit is released as v1.0.0 and followed by one more."""
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    write_app(source, "1.0.0")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "release")
    git(source, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
    (source / "backend.py").write_text("later backend work", encoding="utf-8")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "backend only")
    git(tmp_path, "clone", "-q", "--no-tags", source.as_uri(), "clone")
    return tmp_path / "clone"


def test_only_a_changed_shell_under_a_released_version_fails(clone, capsys):
    assert check_version.main(clone) == 0
    assert "the one released as v1.0.0" in capsys.readouterr().out

    write_app(clone, "1.0.0", script="two")
    assert check_version.main(clone) == 1
    error = capsys.readouterr().err
    assert error.startswith("These files changed, but v1.0.0 is already released: frontend/app.js.")

    write_app(clone, "1.0.1", script="two")
    assert check_version.main(clone) == 0
    assert "v1.0.1 is not released yet" in capsys.readouterr().out
    assert git(clone, "rev-parse", "--is-shallow-repository").strip() == "false", "a full clone stays full"
    assert git(clone, "tag").strip() == "", "no local tag is created"


def test_a_shallow_checkout_without_tags_is_compared_like_in_ci(clone, tmp_path, capsys):
    git(tmp_path, "clone", "-q", "--no-tags", "--depth=1", (tmp_path / "source").as_uri(), "shallow")
    assert check_version.main(tmp_path / "shallow") == 0
    write_app(tmp_path / "shallow", "1.0.0", script="two")
    assert check_version.main(tmp_path / "shallow") == 1
    assert "frontend/app.js" in capsys.readouterr().err


def test_an_unreachable_origin_fails_instead_of_passing(clone, tmp_path, capsys):
    git(clone, "remote", "set-url", "origin", (tmp_path / "missing").as_uri())
    assert check_version.main(clone) == 1
    assert "Version check could not run" in capsys.readouterr().err


def test_same_tree_passes_before_release_tag_and_fails_after(clone, tmp_path, capsys):
    """A PR can pass before another release tags the same version; the exact same tree must fail after."""
    write_app(clone, "1.0.1", script="branch-b")
    git(clone, "add", "-A")
    git(clone, "commit", "-qm", "branch b app shell change")
    tree_before = git(clone, "rev-parse", "HEAD^{tree}").strip()

    assert check_version.main(clone) == 0
    assert "v1.0.1 is not released yet" in capsys.readouterr().out

    source = tmp_path / "source"
    write_app(source, "1.0.1", script="branch-a")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "release v1.0.1 from branch a")
    git(source, "tag", "-a", "v1.0.1", "-m", "v1.0.1")

    assert git(clone, "rev-parse", "HEAD^{tree}").strip() == tree_before
    assert check_version.main(clone) == 1
    error = capsys.readouterr().err
    assert error.startswith("These files changed, but v1.0.1 is already released: frontend/app.js.")
