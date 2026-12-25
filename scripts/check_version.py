"""Fail when the app shell changed but still carries the version of a published release (SPEC-173).

Installed apps notice a deployment only through the service worker, which is byte-identical while
the version stays the same: a shell change under a released version reaches production but never
those devices. Reads the release tag from ``origin``; changes nothing but fetched Git objects.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# `git ls-remote --exit-code` answers 2 when the remote works but has no such ref.
NO_MATCHING_REF = 2


class VersionCheckError(RuntimeError):
    """The check could not be made; it fails instead of passing."""


def _git(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(("git", *arguments), cwd=root, capture_output=True, text=True, encoding="utf-8", check=False)


def _git_output(root: Path, *arguments: str) -> str:
    result = _git(root, *arguments)
    if result.returncode:
        raise VersionCheckError(f"git {arguments[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def released_commit(root: Path, version: str) -> str | None:
    """The commit published as this version, or None when the version has no tag on origin."""
    tag = f"refs/tags/v{version}"
    listing = _git(root, "ls-remote", "--exit-code", "--tags", "origin", tag)
    if listing.returncode == NO_MATCHING_REF:
        return None
    if listing.returncode:
        raise VersionCheckError(f"could not read the tags of origin: {listing.stderr.strip()}")
    # A CI checkout is shallow and has no tags. A full clone must not be made shallow by --depth.
    shallow = _git_output(root, "rev-parse", "--is-shallow-repository") == "true"
    _git_output(root, "fetch", "--quiet", "--no-tags", *(("--depth=1",) if shallow else ()), "origin", tag)
    return _git_output(root, "rev-parse", "FETCH_HEAD^{commit}")


def changed_shell_files(root: Path, commit: str, names: list[str]) -> list[str]:
    """Shell files whose content differs between that commit and the working tree."""
    paths = [f"frontend/{name}" for name in names]
    return _git_output(root, "diff", "--name-only", "--no-renames", commit, "--", *paths).splitlines()


def main(root: Path = ROOT) -> int:
    from scripts.build_frontend import shell_asset_paths

    manifest = json.loads((root / "frontend" / "assets.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    try:
        commit = released_commit(root, version)
        if commit is None:
            print(f"Version check passed: v{version} is not released yet.")
            return 0
        changed = changed_shell_files(root, commit, [name for _url, name in shell_asset_paths(manifest)])
    except VersionCheckError as error:
        print(f"Version check could not run: {error}", file=sys.stderr)
        return 1
    if changed:
        print(f"These files changed, but v{version} is already released: {', '.join(changed)}.\n"
              "Installed apps would never receive them. Raise the version in package.json, package-lock.json and "
              "frontend/assets.json (with cache_name), then run scripts/build_frontend.py --write.", file=sys.stderr)
        return 1
    print(f"Version check passed: the app shell is the one released as v{version}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
