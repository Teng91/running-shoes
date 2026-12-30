"""Fail when the app shell changed but still carries a version that is already used (SPEC-173, SPEC-179).

Installed apps notice a deployment only through the service worker, which is byte-identical while
the version stays the same: a shell change under a released version reaches production but never
those devices. A version is used once it is tagged, or once it reached ``main``: a deployment that was
rolled back, or whose release job failed, leaves no tag but may already be installed. A new version also
needs its own ``cache_name``, or it writes over the files the installed version is still using (SPEC-192). Reads the tag and
``main`` from ``origin``; changes nothing but fetched Git objects.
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


def manifests_on_main(root: Path) -> list[tuple[str, dict]]:
    """Every asset manifest main has had, with the commit that brought it, newest first."""
    shallow = _git_output(root, "rev-parse", "--is-shallow-repository") == "true"
    _git_output(root, "fetch", "--quiet", "--no-tags", *(("--unshallow",) if shallow else ()), "origin", "refs/heads/main")
    # A shell change without a new version never gets past this check, so the commits that changed the
    # manifest are enough. First parents only: a branch's own commits were never deployed.
    manifest = "frontend/assets.json"
    changes = _git_output(root, "log", "--first-parent", "--no-patch", "--diff-filter=AM", "--format=%H",
                          "FETCH_HEAD", "--", manifest).splitlines()
    return [(commit, json.loads(_git_output(root, "show", f"{commit}:{manifest}"))) for commit in changes]


def changed_shell_files(root: Path, commit: str, names: list[str]) -> list[str]:
    """Shell files whose content differs between that commit and the working tree."""
    paths = [f"frontend/{name}" for name in names]
    return _git_output(root, "diff", "--name-only", "--no-renames", commit, "--", *paths).splitlines()


def main(root: Path = ROOT) -> int:
    from scripts.build_frontend import shell_asset_paths

    manifest = json.loads((root / "frontend" / "assets.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    try:
        released = released_commit(root, version)
        history = [] if released else manifests_on_main(root)
        used = [released] if released else [commit for commit, old in history if old.get("version") == version]
        names = [*(name for _url, name in shell_asset_paths(manifest)), "service-worker.js"]
        changed = sorted({file for commit in used for file in changed_shell_files(root, commit, names)})
    except VersionCheckError as error:
        print(f"Version check could not run: {error}", file=sys.stderr)
        return 1
    if changed:
        state = "already released" if released else "already on main and may have been deployed"
        print(f"These files changed, but v{version} is {state}: {', '.join(changed)}.\n"
              "Installed apps would never receive them. Raise the version in package.json, package-lock.json and "
              "frontend/assets.json (with cache_name), then run scripts/build_frontend.py --write.", file=sys.stderr)
        return 1
    cache_name = manifest["cache_name"]
    owners = [old["version"] for _commit, old in history
              if old.get("cache_name") == cache_name and old["version"] != version]
    if owners:
        print(f"v{version} still uses the cache_name of v{owners[0]}: {cache_name}.\n"
              "Installing it would overwrite the files that version is still using. Raise cache_name in "
              "frontend/assets.json, then run scripts/build_frontend.py --write.", file=sys.stderr)
        return 1
    if released:
        print(f"Version check passed: the app shell is the one released as v{version}.")
    else:
        print(f"Version check passed: v{version} is not released yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
