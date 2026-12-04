"""SPEC-048: pushes to main deploy, check and release in a safe, least-privilege order."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "verify.yml").read_text(encoding="utf-8").replace("\r\n", "\n")
TEST_JOBS = {"verify", "frontend-layout", "frontend-e2e", "frontend-pwa"}
BROWSER_JOBS = TEST_JOBS - {"verify"}


def jobs() -> dict[str, str]:
    """Each job's lines without YAML comments (comments may name secrets they explain)."""
    body = WORKFLOW.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z][a-z0-9-]*):\n", body, flags=re.M)
    return {
        name: "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("#"))
        for name, block in zip(parts[1::2], parts[2::2], strict=True)
    }


def needs(block: str) -> set[str]:
    match = re.search(r"^    needs: (?:\[(.*)\]|(\S+))$", block, re.M)
    assert match, block
    return {item.strip() for item in (match.group(1) or match.group(2)).split(",")}


def test_deploy_runs_only_for_main_after_every_test_job():
    workflow_jobs = jobs()
    assert set(workflow_jobs) == TEST_JOBS | {"changes", "deploy", "release-check", "rollback", "release"}
    for trigger in ("push:", "pull_request:", "workflow_dispatch:"):
        assert re.search(rf"^  {trigger}$", WORKFLOW, re.M)
    deploy = workflow_jobs["deploy"]
    assert ("    if: >-\n"
            "      ${{ !cancelled() && github.ref == 'refs/heads/main'\n"
            "      && (github.event_name == 'push' || github.event_name == 'workflow_dispatch')\n"
            "      && !contains(needs.*.result, 'failure') && !contains(needs.*.result, 'cancelled')\n"
            "      && !contains(needs.*.result, 'skipped') }}\n") in deploy
    assert needs(deploy) == TEST_JOBS
    assert needs(workflow_jobs["release-check"]) == {"deploy"}
    assert needs(workflow_jobs["release"]) == {"release-check"}
    assert needs(workflow_jobs["rollback"]) == {"deploy", "release-check"}


def test_ci_tests_each_commit_once_including_docs():
    """SPEC-158 (replacing SPEC-061's branch pushes and weekly run): pull requests and manual
    runs get the full harness, a push runs only on main, and nothing is scheduled. A pull
    request marked ready for review runs too. Documentation-only changes still run verify,
    so docs-check always guards them."""
    triggers = WORKFLOW.split("\non:\n", 1)[1].split("\n\n", 1)[0]
    assert triggers == ("  push:\n    branches: [main]\n  pull_request:\n"
                        "    types: [opened, synchronize, reopened, ready_for_review]\n  workflow_dispatch:")
    assert "paths-ignore" not in WORKFLOW and "schedule" not in triggers and "cron" not in WORKFLOW
    assert "docs_only" not in jobs()["verify"]


def test_a_push_to_main_tests_again_before_deploying():
    """SPEC-158: GitHub Free cannot enforce the ruleset on a private repository, so a merge may
    be untested or behind main; main's push runs every test job (none is skipped on push) and
    deploy needs all of them to pass. Every later job states its condition, because the skipped
    `changes` job would otherwise skip it."""
    workflow_jobs = jobs()
    assert "github.event_name != 'push'" not in WORKFLOW
    assert "    if: ${{ !github.event.pull_request.draft }}\n" in workflow_jobs["verify"]
    assert "    if: ${{ !cancelled() && needs.deploy.result == 'success' }}" in workflow_jobs["release-check"]
    assert ("    if: ${{ !cancelled() && needs.release-check.result == 'success' }}"
            in workflow_jobs["release"])


def test_drafts_run_nothing_and_documentation_only_pull_requests_skip_the_browser_jobs():
    """SPEC-158: a draft runs nothing until it is ready for review; a pull request or push to main
    touching only Markdown or docs/ skips the browser jobs (such a push deploys nothing), and they
    still run whenever the classification fails."""
    workflow_jobs = jobs()
    changes = workflow_jobs["changes"]
    assert ("    if: github.event_name == 'push' || (github.event_name == 'pull_request'"
            " && !github.event.pull_request.draft)\n") in changes
    assert 'gh api "repos/$GITHUB_REPOSITORY/compare/$BEFORE...$GITHUB_SHA"' in changes
    assert "if (.files | length) < 300 then" in changes, "a truncated comparison is never documentation"
    assert "BEFORE: ${{ github.event.before }}" in changes
    assert re.search(r"^    permissions:\n      contents: read\n      pull-requests: read$", changes, re.M)
    assert "secrets." not in changes and "checkout" not in changes
    for name in BROWSER_JOBS:
        block = workflow_jobs[name]
        assert needs(block) == {"changes"}, name
        assert ("    if: ${{ !cancelled() && !github.event.pull_request.draft"
                " && needs.changes.outputs.docs_only != 'true' }}\n") in block, name
    # The classification itself, against a stand-in for `gh api`.
    script = textwrap.dedent(changes.split("        run: |\n", 1)[1])
    assert "--jq '.[] | .filename, (.previous_filename // empty)'" in script
    if os.name != "posix" or shutil.which("bash") is None:
        return
    for files, expected in ((["README.md", "docs/specs/158-x.md", "CHANGELOG.md"], "true"),
                            (["README.md", "frontend/app.js"], "false"),
                            ([".github/pull_request_template.md"], "false"),
                            (["docs/moved.js", "frontend/moved.js"], "false"),
                            ([], "false")):
        listing = shlex.quote("".join(f"{name}\n" for name in files))
        for event in ("pull_request", "push"):
            result = subprocess.run(
                ["bash", "-c", f"gh() {{ printf '%s' {listing}; }}\n{script}"],
                env={**os.environ, "GITHUB_OUTPUT": os.devnull, "GITHUB_REPOSITORY": "o/r", "PR_NUMBER": "1",
                     "GITHUB_EVENT_NAME": event, "BEFORE": "a" * 40, "GITHUB_SHA": "b" * 40},
                capture_output=True, text=True, check=True)
            assert result.stdout.strip() == f"Changes only documentation: {expected}", (event, files)


def test_only_the_deploy_and_rollback_jobs_receive_the_fly_token():
    workflow_jobs = jobs()
    for name, block in workflow_jobs.items():
        if name not in {"deploy", "rollback"}:
            assert "secrets." not in block, name
    deploy, rollback = workflow_jobs["deploy"], workflow_jobs["rollback"]
    assert deploy.count("FLY_API_TOKEN: ${{ secrets.FLY_API_TOKEN }}") == 4
    assert rollback.count("secrets.") == rollback.count("FLY_API_TOKEN: ${{ secrets.FLY_API_TOKEN }}") == 1
    for block in (deploy, rollback):
        for forbidden in ("npm ", "pip install", "scripts/task.py", "browser-setup", "setup-python", "setup-node"):
            assert forbidden not in block, forbidden
        assert "persist-credentials: false" in block
    assert "persist-credentials: false" in workflow_jobs["release-check"]
    assert re.search(r"^permissions:\n  contents: read$", WORKFLOW, re.M)
    assert WORKFLOW.count("contents: write") == 1 and "contents: write" in workflow_jobs["release"]


def test_deploy_takes_a_verified_database_snapshot_before_deploying():
    deploy = jobs()["deploy"]
    snapshot = deploy.index("python scripts/database_backup.py create --source /data/shoes.db")
    assert deploy.index("Require the deploy token") < snapshot < deploy.index("flyctl deploy --remote-only --ha=false")
    assert 'grep -q "Backup created and verified: " snapshot.log' in deploy
    # The remote command, path and success line match what the image actually ships.
    assert 'print(f"Backup created and verified: {path}")' in (ROOT / "scripts" / "database_backup.py").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^COPY scripts/database_backup\.py .*scripts/$", dockerfile, re.M)
    assert "ENV DB_DIR=/data" in dockerfile
    assert 'app = "running-shoes"' in (ROOT / "fly.toml").read_text(encoding="utf-8")
    assert "FLY_APP: running-shoes" in deploy


def test_release_tags_only_new_versions_after_the_release_check():
    release = jobs()["release"]
    assert release.index('git rev-parse -q --verify "refs/tags/$TAG"') < release.index('git tag -a "$TAG"')
    assert 'gh release create "$TAG" --title "$TAG" --notes-file release-notes.md --verify-tag' in release
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    assets = json.loads((ROOT / "frontend" / "assets.json").read_text(encoding="utf-8"))["version"]
    assert package == assets, "the release job refuses to tag disagreeing versions"

    script = textwrap.dedent(WORKFLOW.split("<<'PY'\n", 1)[1].split("\n          PY\n", 1)[0])

    def notes(version: str) -> subprocess.CompletedProcess:
        # The release job runs on a UTF-8 Linux runner; match it on Windows code pages too.
        return subprocess.run([sys.executable, "-c", script, version], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", check=True,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    start = changelog.index(f"## [{package}]")
    body = changelog[changelog.index("\n", start) + 1:changelog.index("\n## [", start + 1)]
    assert notes(package).stdout == "\n" + body.strip() + "\n\n"
    missing = notes("0.0.0-unreleased")
    assert missing.stdout.startswith("## Changes\n\n- ") and "no section for 0.0.0-unreleased" in missing.stderr


def test_production_runs_are_serialized_without_cancelling():
    production = "github.event_name != 'pull_request' && github.ref == 'refs/heads/main'"
    assert (f"  group: ${{{{ {production} && 'production' "
            "|| format('ci-{0}-{1}', github.event_name, github.ref) }}") in WORKFLOW
    # Main never cancels a running deploy; a newer push on another ref supersedes the older run.
    assert f"  cancel-in-progress: ${{{{ !({production}) }}}}" in WORKFLOW


def test_browser_jobs_retry_once_with_a_visible_warning():
    """SPEC-144: a passing retry still leaves a warning, a summary line and the first attempt."""
    workflow_jobs = jobs()
    for job, command in (("frontend-layout", "frontend-layout"), ("frontend-e2e", "frontend-e2e"),
                         ("frontend-pwa", "frontend-pwa"),
                         ("release-check", "release-check --base-url https://running-shoes.fly.dev")):
        task = command.split()[0]
        block = workflow_jobs[job]
        script = "\n".join((
            f"python scripts/task.py {command} && exit 0",
            f'          echo "::warning::{task} failed once; retrying"',
            '          echo "retried=true" >> "$GITHUB_OUTPUT"',
            f'          echo "{task} failed its first attempt and was retried." >> "$GITHUB_STEP_SUMMARY"',
        ))
        assert script in block, job
        assert block.rstrip().count(f"python scripts/task.py {command}") == 2, job
        if job != "release-check":
            move = "mv .artifacts/browser .artifacts/browser-first-attempt"
            assert block.index(move) < block.rindex(f"python scripts/task.py {command}"), job
            upload = block.split("Save the first attempt of a retried run", 1)[1]
            assert "if: always() && steps.attempt.outputs.retried == 'true'" in upload
            assert f"name: {task}-first-attempt" in upload and "path: .artifacts/browser-first-attempt/" in upload
    assert "||" not in workflow_jobs["verify"], "unit, lint and docs checks are deterministic and never retried"


def test_a_failed_release_check_rolls_back_only_when_the_schema_did_not_move():
    """SPEC-144: the previous image comes back automatically; a migration needs the manual script."""
    workflow_jobs = jobs()
    deploy, rollback = workflow_jobs["deploy"], workflow_jobs["rollback"]
    record = deploy.index("Record the running release for a rollback")
    assert deploy.index("Wake the production machine") < record < deploy.index("flyctl deploy --remote-only")
    assert "flyctl machine list -a \"$FLY_APP\" --json | jq -r '[.[].config.image] | unique" in deploy
    assert "jq -r '.schema_version // \"\"'" in deploy
    assert "previous_image: ${{ steps.previous.outputs.image }}" in deploy
    assert ("    if: always() && needs.deploy.result == 'success' && needs.release-check.result == 'failure'"
            in rollback)
    script = rollback.split("run: |", 1)[1]
    schema_check = script.index('if [ "$schema" != "$PREVIOUS_SCHEMA" ]; then')
    assert script.index('if [ -z "$PREVIOUS_IMAGE" ] || [ -z "$PREVIOUS_SCHEMA" ]; then') < schema_check
    assert schema_check < script.index('flyctl deploy --image "$PREVIOUS_IMAGE" --rollback --ha=false')
    assert script.count("exit 1") == 2
    # The schema this commit would migrate to is read from the source it deployed.
    command = "grep -oE '^CURRENT_SCHEMA_VERSION = [0-9]+$' backend/migrations.py | grep -oE '[0-9]+$'"
    assert command in script
    from backend import migrations
    source = (ROOT / "backend" / "migrations.py").read_text(encoding="utf-8")
    assert re.findall(r"^CURRENT_SCHEMA_VERSION = ([0-9]+)$", source, re.M) == [str(migrations.CURRENT_SCHEMA_VERSION)]


def test_main_ruleset_requires_a_green_pull_request_without_bypass():
    """SPEC-061: the versioned ruleset applied to main matches the workflow's test jobs."""
    ruleset = json.loads((ROOT / ".github" / "rulesets" / "main.json").read_text(encoding="utf-8"))
    assert ruleset["enforcement"] == "active" and ruleset["bypass_actors"] == []
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    rules = {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}
    assert {"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= set(rules)
    checks = rules["required_status_checks"]
    assert checks["strict_required_status_checks_policy"] is True
    assert {check["context"] for check in checks["required_status_checks"]} == TEST_JOBS
    assert {check["integration_id"] for check in checks["required_status_checks"]} == {15368}


OFFSITE = (ROOT / ".github" / "workflows" / "offsite-backup.yml").read_text(encoding="utf-8").replace("\r\n", "\n")


def test_daily_offsite_backup_uploads_only_an_encrypted_archive():
    """SPEC-078: the public repository's artifacts must never hold the plain database."""
    code = "\n".join(line for line in OFFSITE.splitlines() if not line.lstrip().startswith("#"))
    assert re.search(r'^  schedule:\n    - cron: "30 19 \* \* \*"', code, re.M)
    assert "workflow_dispatch:" in code
    assert re.search(r"^permissions:\n  contents: read$", code, re.M) and "contents: write" not in code
    steps = code.split("    steps:\n", 1)[1]
    # SPEC-148: the public-key check is the first step, before any data leaves Fly.
    recipient = r'[[ "$BACKUP_AGE_RECIPIENT" =~ ^age1[ac-hj-np-z02-9]{58}$ ]]'
    assert steps.index(recipient) < steps.index("offsite_backup.py")
    assert "exit 1" in steps.split("- uses: actions/checkout", 1)[0]
    # The runner gets only the public key; nothing in the workflow can decrypt an artifact.
    assert steps.count("BACKUP_AGE_RECIPIENT: ${{ vars.BACKUP_AGE_RECIPIENT }}") == 2
    for decrypting in ("BACKUP_PASSPHRASE", "openssl enc", "age --decrypt", "age -d", "--identity", "AGE-SECRET-KEY"):
        assert decrypting not in OFFSITE, decrypting
    assert 'age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" --output "$archive" "$plain"' in steps
    assert steps.index("sudo apt-get install -y -qq --no-install-recommends age") < steps.index("offsite_backup.py")
    assert """trap 'rm -rf "$RUNNER_TEMP/offsite" "$plain"' EXIT""" in steps
    upload = steps.split("actions/upload-artifact", 1)[1]
    assert "path: ${{ runner.temp }}/upload/*.tar.gz.age" in upload
    assert "retention-days: 30" in upload and "if-no-files-found: error" in upload
    assert steps.index('listing=$(tar -tzf "$plain")') < steps.index("age --encrypt"), "contents checked first"
    assert steps.index('!= "age-encryption.org/v1"') < steps.index("actions/upload-artifact"), "format checked"
    assert '--output-dir "$RUNNER_TEMP/offsite"' in steps, "plain snapshots stay outside the checkout"
    assert "persist-credentials: false" in steps
    # SPEC-078 (v4.20.4): grep -q must not close tar's pipe early under pipefail.
    assert "tar -tzf - | grep -Eq" not in steps
    for part in (r"\.db$", r"\.db\.sha256$", r"manifest\.json$"):
        assert part in steps, part
    for leak in ("cat ", "sqlite3", "row_counts", "set -x"):
        assert leak not in steps, leak


def _encrypt_step_script() -> str:
    step = OFFSITE.split("      - name: Encrypt the snapshot to the public key and delete the plain copy\n", 1)[1]
    body = step.split("        run: |\n", 1)[1].split("\n      - uses: actions/upload-artifact", 1)[0]
    return textwrap.dedent(body)


@pytest.mark.skipif(os.name != "posix" or shutil.which("bash") is None, reason="runs the workflow's bash step")
@pytest.mark.parametrize("case", ["complete", "missing_manifest", "unencrypted_output"])
def test_offsite_encrypt_step_uploads_only_an_age_file_and_removes_the_plain_copy(tmp_path, case):
    """SPEC-148: the runner cannot decrypt, so the step proves the contents before and the format after."""
    runner_temp = tmp_path / "runner"
    snapshot = runner_temp / "offsite" / "running-shoes-20261129T000000Z"
    snapshot.mkdir(parents=True)
    names = ["shoes.db", "shoes.db.sha256"] + ([] if case == "missing_manifest" else ["manifest.json"])
    for name in names:
        (snapshot / name).write_text("synthetic", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    header = "not-age" if case == "unencrypted_output" else "age-encryption.org/v1"
    fake_age = fake_bin / "age"
    # Stands in for `age --encrypt --recipient R --output OUT IN`: the header line, then the input.
    fake_age.write_text(f'#!/bin/sh\nprintf "%s\\n" "{header}" > "$5"\ncat "$6" >> "$5"\n', encoding="utf-8")
    fake_age.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", _encrypt_step_script()],
        env={**os.environ, "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(runner_temp),
             "FLY_APP": "running-shoes", "BACKUP_AGE_RECIPIENT": "age1" + "q" * 58},
        capture_output=True, text=True, check=False)
    archives = list((runner_temp / "upload").glob("*.tar.gz.age"))
    assert not (runner_temp / "offsite").exists() and not (runner_temp / "snapshot.tar.gz").exists()
    if case == "complete":
        assert result.returncode == 0, result.stderr
        assert len(archives) == 1 and archives[0].read_bytes().startswith(b"age-encryption.org/v1\n")
        assert "Encrypted archive ready: running-shoes-" in result.stdout
    elif case == "missing_manifest":
        assert result.returncode != 0 and "missing manifest" in result.stdout and archives == []
    else:
        assert result.returncode != 0 and "not age-encrypted" in result.stdout and archives == []


def test_fly_token_jobs_run_in_the_production_environment():
    """SPEC-148: FLY_API_TOKEN is a secret of the production environment, which only main may use.

    Every job that reads it names the environment and no other job does, so a test or browser
    job never runs with production's secrets.
    """
    offsite = "\n".join(line for line in OFFSITE.splitlines() if not line.lstrip().startswith("#"))
    backup = offsite.split("\n  backup:\n", 1)[1]
    blocks = {**jobs(), "offsite-backup": backup}
    holders = {name for name, block in blocks.items() if "secrets.FLY_API_TOKEN" in block}
    assert holders == {"deploy", "rollback", "offsite-backup"}
    production = re.compile(r"^    environment:(?: production|\n      name: production\n      url: \S+)$", re.M)
    for name, block in blocks.items():
        assert bool(production.search(block)) == (name in holders), name
        assert ("environment:" in block) == (name in holders), name


def test_the_private_repository_runs_only_the_daily_backup_on_a_schedule():
    """SPEC-158 (ending SPEC-116's daily re-enable): GitHub disables the schedules of a public
    repository after 60 days without a commit, not of a private one, so no job keeps them
    alive and no workflow grants actions: write; the backup is the only scheduled workflow."""
    workflows = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / ".github" / "workflows").glob("*.yml")}
    scheduled = {name for name, text in workflows.items() if re.search(r"^  schedule:$", text, re.M)}
    assert scheduled == {"offsite-backup.yml"}
    code = "\n".join(line for line in OFFSITE.splitlines() if not line.lstrip().startswith("#"))
    assert re.findall(r"^  ([a-z][a-z0-9-]*):$", code.split("\njobs:\n", 1)[1], re.M) == ["backup"]
    for name, text in workflows.items():
        assert "actions: write" not in text and "/enable" not in text, name


def test_every_action_from_another_repository_is_pinned_to_a_commit():
    """SPEC-087: a moved tag must not change what runs next to FLY_API_TOKEN or BACKUP_PASSPHRASE.

    Dependabot (``.github/dependabot.yml``) updates the commit and its release comment together.
    """
    remote = []
    for path in sorted((ROOT / ".github").rglob("*.yml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^\s*(?:- )?uses: (\S+)(.*)$", line)
            if match and not match.group(1).startswith("./"):
                remote.append((path.name, match.group(1), match.group(2)))
    assert len(remote) > 10, remote
    for name, action, comment in remote:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", action), f"{name}: {action} is not pinned to a commit"
        assert re.fullmatch(r" # v?\d+(?:[.]\d+)*", comment), f"{name}: {action} must name its release"


def test_image_ships_every_rollback_script_and_pins_its_base_by_digest():
    """SPEC-134: a production rollback needs no file transfer, and every build gets the same base."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copy = re.search(r"^COPY scripts/database_backup\.py (.*) scripts/$", dockerfile, re.M)
    assert copy is not None and "scripts/*.sql" in copy.group(1).split()
    documented = set(re.findall(r"scripts/(rollback_[a-z_]+\.sql)", (ROOT / "AGENTS.md").read_text(encoding="utf-8")))
    shipped = {path.name for path in (ROOT / "scripts").glob("*.sql")}
    assert documented and documented <= shipped
    assert not any(pattern.strip() in {"scripts/", "scripts/*.sql", "*.sql"}
                   for pattern in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines())
    base = re.search(r"^FROM (\S+)$", dockerfile, re.M)
    assert base is not None and re.fullmatch(r"python:3\.13-slim@sha256:[0-9a-f]{64}", base.group(1))
    dependabot = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert re.search(r"- package-ecosystem: docker\n\s+directory: \"/\"", dependabot)


def test_ci_lint_and_lock_files_target_the_image_python_version():
    """SPEC-146: CI, ruff, mypy and the lock-file compile all use the production image's Python."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    base = re.search(r"^FROM python:(\d+)\.(\d+)-slim@", dockerfile, re.M)
    assert base is not None
    version = f"{base.group(1)}.{base.group(2)}"
    pinned = [(path.relative_to(ROOT).as_posix(), found)
              for path in sorted((ROOT / ".github").rglob("*.yml"))
              for found in re.findall(r'python-version: "([^"]+)"', path.read_text(encoding="utf-8"))]
    assert {".github/workflows/verify.yml", ".github/workflows/offsite-backup.yml",
            ".github/actions/browser-setup/action.yml"} <= {path for path, _ in pinned}
    assert all(found == version for _, found in pinned), pinned
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^target-version = "py{base.group(1)}{base.group(2)}"$', pyproject, re.M)
    assert re.search(rf'^python_version = "{re.escape(version)}"$', pyproject, re.M)
    compiles = re.findall(r"uv pip compile .*?--python-version (\S+) .*requirements(?:-dev)?\.in",
                          (ROOT / "README.md").read_text(encoding="utf-8"))
    assert len(compiles) == 2 and set(compiles) == {version}


def test_security_policy_offers_private_reporting():
    """SPEC-148: a public repository tells reporters how to disclose privately and what not to test."""
    policy = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "https://github.com/Teng91/running-shoes/security/advisories/new" in policy
    assert "## 支援的版本" in policy and "## 測試規範" in policy and "## 範圍" in policy
    assert "不要" in policy.split("## 回報漏洞", 1)[1].split("##", 1)[0], "public issues are ruled out"
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", policy), "no personal address in a public file"
    assert "[SECURITY.md](SECURITY.md)" in (ROOT / "README.md").read_text(encoding="utf-8")
