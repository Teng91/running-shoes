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
TEST_JOBS = {"verify", "frontend-browser"}
BROWSER_SUITES = ("frontend-layout", "frontend-e2e", "frontend-pwa")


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
    assert set(workflow_jobs) == TEST_JOBS | {"deploy", "release-check", "rollback", "release"}
    for trigger in ("push:", "pull_request:", "workflow_dispatch:"):
        assert re.search(rf"^  {trigger}$", WORKFLOW, re.M)
    deploy = workflow_jobs["deploy"]
    assert ("    if: >-\n"
            "      ${{ !cancelled() && github.ref == 'refs/heads/main'\n"
            "      && (github.event_name == 'push' || github.event_name == 'workflow_dispatch')\n"
            "      && needs.verify.result == 'success'\n"
            "      && needs.verify.outputs.deploy_needed == 'true'\n"
            "      && (needs.frontend-browser.result == 'success'\n"
            "      || (needs.frontend-browser.result == 'skipped'\n"
            "      && (needs.verify.outputs.tree_verified == 'true'"
            " || needs.verify.outputs.browser_scope == 'none'))) }}\n") in deploy
    assert needs(deploy) == TEST_JOBS
    assert needs(workflow_jobs["release-check"]) == {"deploy"}
    assert needs(workflow_jobs["release"]) == {"verify", "deploy", "release-check"}
    assert needs(workflow_jobs["rollback"]) == {"deploy", "release-check"}


def test_ci_tests_each_commit_once_including_docs():
    """SPEC-158/159: pull requests and manual runs get the harness, a push runs only on main,
    and nothing is scheduled. A pull request marked ready for review runs too. Non-browser
    changes still run verify, so docs-check and unit tests always guard them."""
    triggers = WORKFLOW.split("\non:\n", 1)[1].split("\n\n", 1)[0]
    assert triggers == ("  push:\n    branches: [main]\n  pull_request:\n"
                        "    types: [opened, synchronize, reopened, ready_for_review]\n  workflow_dispatch:")
    assert "paths-ignore" not in WORKFLOW and "schedule" not in triggers and "cron" not in WORKFLOW
    assert "  changes:\n" not in WORKFLOW


def test_main_push_checks_tree_verification_and_release_gate():
    """SPEC-159: main skips duplicate tests only when this exact tree SHA already passed the
    required checks in a pull_request run; release runs only for a version without its tag or release
    whose deployment passed the release check, in this run or an earlier one (SPEC-179)."""
    workflow_jobs = jobs()
    assert "github.event_name != 'push'" not in WORKFLOW
    assert "    if: ${{ !github.event.pull_request.draft }}\n" in workflow_jobs["verify"]
    assert "    if: ${{ !cancelled() && needs.deploy.result == 'success' }}" in workflow_jobs["release-check"]
    assert ("    if: >-\n"
            "      ${{ !cancelled() && github.ref == 'refs/heads/main'\n"
            "      && needs.verify.result == 'success'\n"
            "      && needs.verify.outputs.needs_release == 'true'\n"
            "      && (needs.release-check.result == 'success'\n"
            "      || (needs.verify.outputs.deploy_needed == 'false'\n"
            "      && needs.verify.outputs.live_commit != '')) }}\n") in workflow_jobs["release"]
    assert ("COMMIT: ${{ needs.release-check.result == 'success' && github.sha"
            " || needs.verify.outputs.live_commit }}") in workflow_jobs["release"]
    for output in ("live_commit: ${{ steps.classify.outputs.live_commit }}",
                   "needs_release: ${{ steps.release_state.outputs.needs_release }}"):
        assert output in workflow_jobs["verify"]
    assert "needs_release" not in workflow_jobs["deploy"], "asked once, whether or not this push deploys"


def _verify_step_script(step_name: str) -> str:
    verify_job = jobs()["verify"]
    after = verify_job.split(f"      - name: {step_name}\n", 1)[1]
    body = after.split("        run: |\n", 1)[1].split("\n      - ", 1)[0]
    return textwrap.dedent(body)


RUNS_BASH_AND_JQ = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None or shutil.which("jq") is None,
    reason="runs the workflow's bash steps, with jq standing in for gh --jq")
LIVE, BEFORE, HEAD = "1" * 40, "a" * 40, "b" * 40
RUN_LIST = "repos/o/r/actions/workflows/verify.yml/runs?branch=main&status=completed&per_page=50"
# Answers `gh api PATH --jq FILTER` from files, running the workflow's own filter. Like gh, a failed
# call still prints what it has: the error body, or the pages before the one that failed.
FAKE_GH = """
gh() {
  local path="" filter=. name
  while [ $# -gt 0 ]; do
    case "$1" in
      api|--paginate) shift ;;
      --jq) filter=$2; shift 2 ;;
      *) path=$1; shift ;;
    esac
  done
  name="$RESPONSES/${path//[^A-Za-z0-9]/_}"
  if [ ! -f "$name" ]; then echo '{"message":"Not Found","status":"404"}'; return 1; fi
  jq -r "$filter" "$name" || return 1
  [ ! -f "$name.fails" ]
}
"""


def _comparison(*files: str, status: str = "ahead") -> dict:
    return {"status": status, "files": [{"filename": name} for name in files]}


def _job(name: str, conclusion: str, attempt: int = 1) -> dict:
    return {"name": name, "conclusion": conclusion, "run_attempt": attempt}


DEPLOYED = [_job("deploy", "success"), _job("release-check", "success"), _job("rollback", "skipped")]
NOT_DEPLOYED = [_job("deploy", "skipped"), _job("release-check", "skipped"), _job("rollback", "skipped")]


def _run_classify(tmp_path: Path, event: str, *, push: dict | None = None, pull: list[str] | None = None,
                  since_live: dict | None = None, runs: list[tuple[str, list[dict]]] | None = None,
                  failing: tuple[str, ...] = ()) -> str:
    """The step's classification. ``runs`` are the earlier runs on main (commit, jobs), newest first;
    by default BEFORE is live. A response left out answers 404; ``failing`` ones print, then fail."""
    runs = [(BEFORE, DEPLOYED)] if runs is None else runs
    responses: dict[str, object] = {RUN_LIST: {"workflow_runs": [
        {"id": 100 + index, "event": "push", "head_sha": sha, "run_started_at": f"2026-12-26T{20 - index:02}:00:00Z"}
        for index, (sha, _jobs) in enumerate(runs)]}}
    for index, (_sha, run_jobs) in enumerate(runs):
        responses[f"repos/o/r/actions/runs/{100 + index}/jobs?filter=all&per_page=100"] = {"jobs": run_jobs}
    if push is not None:
        responses[f"repos/o/r/compare/{BEFORE}...{HEAD}"] = push
    if since_live is not None:
        responses[f"repos/o/r/compare/{LIVE}...{HEAD}"] = since_live
    if pull is not None:
        responses["repos/o/r/pulls/1/files"] = [{"filename": name} for name in pull]
    shutil.rmtree(tmp_path / "responses", ignore_errors=True)
    (tmp_path / "responses").mkdir()
    for path, payload in responses.items():
        file = tmp_path / "responses" / re.sub(r"[^A-Za-z0-9]", "_", path)
        file.write_text(json.dumps(payload), encoding="utf-8")
        if path in failing:
            file.with_name(f"{file.name}.fails").touch()
    (tmp_path / "classify_output").write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", "-e", "-c", f"{FAKE_GH}\n{_verify_step_script('Classify changed files')}"],
        env={**os.environ, "RESPONSES": str(tmp_path / "responses"), "GITHUB_OUTPUT": str(tmp_path / "classify_output"),
             "GITHUB_REPOSITORY": "o/r", "PR_NUMBER": "1", "GITHUB_EVENT_NAME": event, "BEFORE": BEFORE,
             "GITHUB_SHA": HEAD, "GITHUB_RUN_ID": "999"},
        capture_output=True, text=True, check=True)
    return result.stdout.strip().splitlines()[-1].removeprefix("Classification: ")


def test_drafts_run_nothing_and_change_classification_scopes_browser_and_deploy(tmp_path):
    """SPEC-159: classification lives inside verify (no extra job), scopes browser runs
    (none/e2e_only/all) and skips deploys for non-production changes, failing closed."""
    workflow_jobs = jobs()
    verify_job = workflow_jobs["verify"]
    browser = workflow_jobs["frontend-browser"]
    assert re.search(
        r"^    permissions:\n      contents: read\n      pull-requests: read\n      actions: read$",
        verify_job, re.M)
    assert needs(browser) == {"verify"}
    assert "needs.verify.outputs.browser_scope != 'none'" in browser
    assert "needs.verify.outputs.tree_verified != 'true'" in browser
    if os.name != "posix" or shutil.which("bash") is None or shutil.which("jq") is None:
        return
    cases = (
        (["README.md", "docs/specs/159-x.md", "CHANGELOG.md"], "none", "false"),
        (["unit_tests/test_api.py", "unit_tests/conftest.py"], "none", "false"),
        (["unit_tests/frontend_layout.cjs"], "all", "false"),
        (["unit_tests/api_contract.json"], "all", "true"),
        (["backend/routers/runs.py", "unit_tests/test_api.py"], "e2e_only", "true"),
        (["README.md", "frontend/app.js"], "all", "true"),
        ([".github/pull_request_template.md"], "all", "false"),
        # SPEC-165: check-only scripts skip browsers; only image and pipeline inputs deploy.
        (["scripts/check_architecture.py", "unit_tests/test_architecture_boundaries.py", "AGENTS.md"], "none", "false"),
        (["scripts/architecture_ratchet.json", "scripts/check_docs.py", "scripts/offsite_backup.py"], "none", "false"),
        (["scripts/check_version.py"], "none", "false"),
        (["scripts/database_backup.py"], "none", "true"),
        (["scripts/rollback_schema_sixteen.sql", "backend/migrations.py"], "e2e_only", "true"),
        (["scripts/build_frontend.py"], "all", "false"),
        (["scripts/release_check.py"], "all", "true"),
        ([".github/workflows/offsite-backup.yml"], "all", "false"),
        ([".github/workflows/verify.yml"], "all", "true"),
        (["package.json", "CHANGELOG.md"], "all", "true"),
        (["requirements.txt"], "e2e_only", "true"),
        (["Dockerfile"], "all", "true"),
        ([".dockerignore"], "all", "true"),
        (["docs/moved.js", "frontend/moved.js"], "all", "true"),
        ([], "all", "true"),
    )
    for files, scope, deploy_needed in cases:
        expected = f"browser_scope={scope}, deploy_needed={deploy_needed}"
        assert _run_classify(tmp_path, "pull_request", pull=files) == expected, files
        assert _run_classify(tmp_path, "push", push=_comparison(*files)) == expected, files
    truncated = _comparison(*(f"docs/{number}.md" for number in range(300)))
    assert _run_classify(tmp_path, "push", push=truncated) == "browser_scope=all, deploy_needed=true"
    assert _run_classify(tmp_path, "workflow_dispatch").startswith("browser_scope=all, deploy_needed=true")


@RUNS_BASH_AND_JQ
@pytest.mark.parametrize(("earlier", "since_live", "expected"), [
    # Replaced while waiting, or [skip ci]: there is no run, or one without jobs.
    pytest.param([], ["backend/agent.py", "README.md"], "e2e_only, true", id="no_run"),
    pytest.param([(BEFORE, [])], ["frontend/app.js", "README.md"], "all, true", id="cancelled_while_waiting"),
    pytest.param([(BEFORE, NOT_DEPLOYED)], ["backend/agent.py", "README.md"], "e2e_only, true", id="tests_failed"),
    pytest.param([(BEFORE, NOT_DEPLOYED)], ["docs/a.md", "README.md"], "none, false", id="only_docs_since"),
    # A frontend test that ships nothing does not make every later docs-only push run the browsers.
    pytest.param([(BEFORE, NOT_DEPLOYED)], ["unit_tests/frontend_layout.cjs", "README.md"], "none, false",
                 id="only_tests_since"),
])
def test_docs_only_push_deploys_what_an_earlier_run_left_undeployed(tmp_path, earlier, since_live, expected):
    """SPEC-176: main compares with the live commit, not only with this push, and tests what it ships."""
    scope, deploy_needed = expected.split(", ")
    result = _run_classify(tmp_path, "push", push=_comparison("README.md"), since_live=_comparison(*since_live),
                           runs=[*earlier, (LIVE, DEPLOYED)])
    assert result == f"browser_scope={scope}, deploy_needed={deploy_needed}"


@RUNS_BASH_AND_JQ
@pytest.mark.parametrize(("previous", "deploy_needed"), [
    pytest.param(DEPLOYED, "false", id="deployed"),
    pytest.param([_job("deploy", "failure"), _job("deploy", "success", 2), _job("release-check", "success", 2)],
                 "false", id="deployed_on_a_second_attempt"),
    pytest.param([_job("deploy", "failure"), _job("release-check", "skipped")], "true", id="deploy_failed"),
    pytest.param([_job("deploy", "cancelled")], "true", id="deploy_cancelled"),
    pytest.param([_job("deploy", "success"), _job("release-check", "failure"), _job("rollback", "success")],
                 "true", id="rolled_back"),
    pytest.param([_job("deploy", "success"), _job("release-check", "failure"), _job("rollback", "failure")],
                 "true", id="rollback_failed"),
    # Checking again after the rollback says nothing about the commit that was rolled back.
    pytest.param([_job("deploy", "success"), _job("release-check", "failure"), _job("rollback", "success"),
                  _job("release-check", "success", 2), _job("rollback", "skipped", 2)],
                 "true", id="rolled_back_then_checked_again"),
])
def test_only_a_checked_deploy_that_was_not_rolled_back_counts_as_live(tmp_path, previous, deploy_needed):
    """SPEC-176: after a deploy that did not end well, the next push deploys, whatever it changes."""
    result = _run_classify(tmp_path, "push", push=_comparison("README.md"), runs=[(BEFORE, previous), (LIVE, DEPLOYED)],
                           since_live=_comparison("README.md"))
    assert result.endswith(f"deploy_needed={deploy_needed}")


@RUNS_BASH_AND_JQ
def test_unknown_live_commit_or_failed_calls_deploy_and_test_everything(tmp_path):
    """SPEC-176: a failed call's output (pages so far, or the error body) is never taken as the list."""
    everything = "browser_scope=all, deploy_needed=true"
    docs = _comparison("README.md")
    earlier = [(BEFORE, NOT_DEPLOYED), (LIVE, DEPLOYED)]
    assert _run_classify(tmp_path, "push", push=docs, runs=[]) == everything, "no run"
    assert _run_classify(tmp_path, "push", push=docs, runs=[(BEFORE, NOT_DEPLOYED)]) == everything, "none deployed"
    assert _run_classify(tmp_path, "push", push=docs, failing=(RUN_LIST,)) == everything
    jobs_path = "repos/o/r/actions/runs/100/jobs?filter=all&per_page=100"
    assert _run_classify(tmp_path, "push", push=docs, failing=(jobs_path,)) == everything
    assert _run_classify(tmp_path, "push", push=docs, runs=earlier) == everything, "comparison answers 404"
    diverged = _comparison("README.md", status="diverged")
    assert _run_classify(tmp_path, "push", push=docs, runs=earlier, since_live=diverged) == everything
    # This push's own list is missing, but nothing since the live commit ships: test all, deploy nothing.
    assert _run_classify(tmp_path, "push", runs=earlier, since_live=docs) == "browser_scope=all, deploy_needed=false"
    partial = _run_classify(tmp_path, "pull_request", pull=["CHANGELOG.md", "README.md"],
                            failing=("repos/o/r/pulls/1/files",))
    assert partial == everything
    assert _run_classify(tmp_path, "pull_request") == everything, "the error body is not a file name"


@RUNS_BASH_AND_JQ
@pytest.mark.parametrize("status", ["identical", "behind"])
def test_rerunning_an_old_docs_only_push_never_puts_old_code_back(tmp_path, status):
    """SPEC-176: when production already has this commit or a newer one, only the push itself counts."""
    newer = _comparison(status=status)
    for file, deploy_needed in (("README.md", "false"), ("backend/agent.py", "true")):
        result = _run_classify(tmp_path, "push", push=_comparison(file), since_live=newer, runs=[(LIVE, DEPLOYED)])
        assert result.endswith(f"deploy_needed={deploy_needed}"), file


def _live_commit_output(tmp_path: Path) -> str:
    """The commit the last classification found live and older than this one."""
    lines = (tmp_path / "classify_output").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)["live_commit"]


@RUNS_BASH_AND_JQ
def test_docs_only_push_can_release_what_an_earlier_run_deployed(tmp_path):
    """SPEC-179: a failed release job leaves its commit live, so the next push knows what to tag; an old
    run started again does not, because the live commit is not the version it carries."""
    docs = _comparison("README.md")
    result = _run_classify(tmp_path, "push", push=docs, runs=[(BEFORE, [*DEPLOYED, _job("release", "failure")])])
    assert result.endswith("deploy_needed=false") and _live_commit_output(tmp_path) == BEFORE
    for status in ("identical", "behind"):
        result = _run_classify(tmp_path, "push", push=docs, since_live=_comparison(status=status), runs=[(LIVE, DEPLOYED)])
        assert result.endswith("deploy_needed=false") and _live_commit_output(tmp_path) == ""


@RUNS_BASH_AND_JQ
@pytest.mark.parametrize(("found", "needs_release"), [
    pytest.param(("git/ref/tags/v1.0.1", "releases/tags/v1.0.1"), "false", id="published"),
    pytest.param(("git/ref/tags/v1.0.1",), "true", id="tag_without_release"),
    pytest.param(("releases/tags/v1.0.1",), "true", id="release_without_tag"),
    pytest.param((), "true", id="new_version_or_failed_calls"),
])
def test_main_asks_for_a_release_while_the_tag_or_the_release_is_missing(tmp_path, found, needs_release):
    """SPEC-179: asked on every push to main, not only on one that deploys."""
    name = "Check whether this version still lacks its tag or release"
    step = jobs()["verify"].split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]
    assert "        if: github.ref == 'refs/heads/main'\n" in step
    (tmp_path / "package.json").write_text('{"version": "1.0.1"}', encoding="utf-8")
    for path in found:
        (tmp_path / re.sub(r"[^A-Za-z0-9]", "_", f"repos/o/r/{path}")).write_text("{}", encoding="utf-8")
    result = subprocess.run(
        ["bash", "-e", "-c", f"{FAKE_GH}\n{_verify_step_script(name)}"], cwd=tmp_path,
        env={**os.environ, "RESPONSES": str(tmp_path), "GITHUB_OUTPUT": os.devnull, "GITHUB_REPOSITORY": "o/r"},
        capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[-1] == f"Release state: v1.0.1, needs_release={needs_release}"


def _run_tree_check(tmp_path: Path, *, scope: str, pr_tree: str, jobs_payload: dict,
                    event: str = "push", ref: str = "refs/heads/main") -> str:
    script = _verify_step_script("Check if this exact tree already passed CI")
    output_file = tmp_path / "github_output.txt"
    output_file.write_text("", encoding="utf-8")
    payload_file = tmp_path / "jobs.json"
    payload_file.write_text(json.dumps(jobs_payload), encoding="utf-8")
    fake_gh = textwrap.dedent(f"""
        gh() {{
          case "$2" in
            repos/o/r/git/commits/mainsha) printf 'tree-main\\n' ;;
            repos/o/r/git/commits/prsha) printf '{pr_tree}\\n' ;;
            repos/o/r/actions/workflows/verify.yml/runs*) printf '99 prsha\\n' ;;
            repos/o/r/actions/runs/99/jobs) cat {shlex.quote(str(payload_file))} ;;
            *) return 1 ;;
          esac
        }}
    """)
    subprocess.run(
        ["bash", "-c", f"{fake_gh}\n{script}"],
        env={**os.environ, "GITHUB_OUTPUT": str(output_file), "GITHUB_REPOSITORY": "o/r",
             "GITHUB_EVENT_NAME": event, "GITHUB_REF": ref, "GITHUB_SHA": "mainsha",
             "BROWSER_SCOPE": scope},
        capture_output=True, text=True, check=True)
    return output_file.read_text(encoding="utf-8").strip()


@RUNS_BASH_AND_JQ
def test_tree_sha_check_only_skips_when_exact_tree_passed_required_steps(tmp_path):
    """SPEC-159: main reuses a PR result only when the Git tree SHA matches and every required
    step for the current browser scope succeeded (drafts and stale merges never skip)."""
    full_jobs = {"jobs": [
        {"name": "verify", "conclusion": "success",
         "steps": [{"name": "Run repository harness", "conclusion": "success"}]},
        {"name": "frontend-browser", "conclusion": "success", "steps": [
            {"name": "Run layout matrix", "conclusion": "success"},
            {"name": "Run browser CRUD flow", "conclusion": "success"},
            {"name": "Run PWA upgrade and offline flow", "conclusion": "success"},
            {"name": "Verify downloaded trace, screenshot and error contents", "conclusion": "success"},
        ]},
    ]}
    e2e_only_jobs = {"jobs": [
        {"name": "verify", "conclusion": "success",
         "steps": [{"name": "Run repository harness", "conclusion": "success"}]},
        {"name": "frontend-browser", "conclusion": "success",
         "steps": [{"name": "Run browser CRUD flow", "conclusion": "success"}]},
    ]}
    draft_jobs = {"jobs": [{"name": "verify", "conclusion": "skipped", "steps": []}]}

    assert _run_tree_check(tmp_path, scope="all", pr_tree="tree-main", jobs_payload=full_jobs) == "verified=true"
    assert _run_tree_check(tmp_path, scope="e2e_only", pr_tree="tree-main", jobs_payload=e2e_only_jobs) == "verified=true"
    assert _run_tree_check(tmp_path, scope="all", pr_tree="tree-main", jobs_payload=e2e_only_jobs) == "verified=false"
    assert _run_tree_check(tmp_path, scope="all", pr_tree="tree-stale", jobs_payload=full_jobs) == "verified=false"
    assert _run_tree_check(tmp_path, scope="none", pr_tree="tree-main", jobs_payload=draft_jobs) == "verified=false"
    assert _run_tree_check(tmp_path, scope="all", pr_tree="tree-main", jobs_payload=full_jobs,
                           event="workflow_dispatch") == "verified=false"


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
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    assert {lock["version"], lock["packages"][""]["version"]} == {package}, "npm install would rewrite the lock file"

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


# Stands in for `gh release view|create TAG …`: a file per published release, a log of what was created.
FAKE_RELEASES = """
gh() {
  case "$1 $2" in
    "release view") [ -f "$RELEASES/$3" ] ;;
    "release create")
      if [ -n "$CREATE_FAILS" ] || [ -f "$RELEASES/$3" ]; then return 1; fi
      cp release-notes.md "$RELEASES/$3" ;;
    *) return 2 ;;
  esac
}
"""


@pytest.mark.skipif(os.name != "posix" or shutil.which("bash") is None, reason="runs the workflow's bash step")
def test_rerunning_the_release_job_adds_only_what_is_missing(tmp_path):
    """SPEC-179: a tag without a GitHub Release, or the reverse, is completed and never duplicated."""
    step = WORKFLOW.split("      - name: Tag and publish the version\n", 1)[1]
    script = textwrap.dedent(step.split("        run: |\n", 1)[1])
    origin, checkout, releases = tmp_path / "origin.git", tmp_path / "checkout", tmp_path / "releases"
    releases.mkdir()

    def git(*arguments: str, cwd: Path = checkout) -> str:
        identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")
        return subprocess.run(("git", *identity, *arguments), cwd=cwd, capture_output=True, text=True,
                              check=True).stdout.strip()

    def release(create_fails: str = "") -> int:
        return subprocess.run(
            ["bash", "-e", "-c", f"{FAKE_RELEASES}\n{script}"], cwd=checkout,
            env={**os.environ, "RELEASES": str(releases), "CREATE_FAILS": create_fails, "COMMIT": deployed,
                 "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "tag.gpgsign", "GIT_CONFIG_VALUE_0": "false"},
            capture_output=True, text=True, check=False).returncode

    git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    git("init", "-q", "-b", "main", str(checkout), cwd=tmp_path)
    git("remote", "add", "origin", str(origin))
    (checkout / "frontend").mkdir()
    for name in ("package.json", "frontend/assets.json"):
        (checkout / name).write_text('{"version": "1.0.1"}', encoding="utf-8")
    (checkout / "CHANGELOG.md").write_text("# Changelog\n\n## [1.0.1] - 2026-12-27\n\n- Notes\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "deployed")
    deployed = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "docs only")

    assert release(create_fails="1") != 0, "the job stays failed"
    assert git("rev-parse", "v1.0.1^{commit}", cwd=origin) == deployed, "the checked commit, not the newest"
    assert not list(releases.iterdir())
    tag = git("rev-parse", "v1.0.1", cwd=origin)
    assert release() == 0
    assert (releases / "v1.0.1").read_text(encoding="utf-8").strip() == "- Notes"
    assert release() == 0, "nothing is missing"
    assert git("rev-parse", "v1.0.1", cwd=origin) == tag, "the tag never moves"
    git("tag", "-d", "v1.0.1")
    git("push", "-q", "origin", ":refs/tags/v1.0.1")
    assert release() == 0
    assert git("rev-parse", "v1.0.1^{commit}", cwd=origin) == deployed, "a missing tag is added to an existing release"


def test_production_runs_are_serialized_without_cancelling():
    production = "github.event_name != 'pull_request' && github.ref == 'refs/heads/main'"
    assert (f"  group: ${{{{ {production} && 'production' "
            "|| format('ci-{0}-{1}', github.event_name, github.ref) }}") in WORKFLOW
    # Main never cancels a running deploy; a newer push on another ref supersedes the older run.
    assert f"  cancel-in-progress: ${{{{ !({production}) }}}}" in WORKFLOW


def test_browser_jobs_retry_once_with_a_visible_warning():
    """SPEC-144/159: each browser suite and release-check retries once with a visible warning,
    a summary line and a preserved first-attempt artifact; verify never retries."""
    workflow_jobs = jobs()
    browser = workflow_jobs["frontend-browser"]
    for suite, step_id in (("frontend-layout", "layout"), ("frontend-e2e", "e2e"), ("frontend-pwa", "pwa")):
        script = "\n".join((
            f"python scripts/task.py {suite} && exit 0",
            f'          echo "::warning::{suite} failed once; retrying"',
            '          echo "retried=true" >> "$GITHUB_OUTPUT"',
            f'          echo "{suite} failed its first attempt and was retried." >> "$GITHUB_STEP_SUMMARY"',
        ))
        assert script in browser, suite
        assert browser.count(f"python scripts/task.py {suite}") == 2, suite
        move = f"mv .artifacts/browser .artifacts/browser-{step_id}-first-attempt"
        assert browser.index(move) < browser.rindex(f"python scripts/task.py {suite}"), suite
        assert f"if: always() && steps.{step_id}.outputs.retried == 'true'" in browser
        assert f"name: {suite}-first-attempt" in browser
    release_check = workflow_jobs["release-check"]
    rc_cmd = "release-check --base-url https://running-shoes.fly.dev"
    rc_script = "\n".join((
        f"python scripts/task.py {rc_cmd} && exit 0",
        '          echo "::warning::release-check failed once; retrying"',
        '          echo "retried=true" >> "$GITHUB_OUTPUT"',
        '          echo "release-check failed its first attempt and was retried." >> "$GITHUB_STEP_SUMMARY"',
    ))
    assert rc_script in release_check
    assert release_check.count(f"python scripts/task.py {rc_cmd}") == 2
    rc_move = "if [ -d .artifacts/browser ]; then mv .artifacts/browser .artifacts/browser-release-check-first-attempt; fi"
    assert release_check.index(rc_move) < release_check.rindex(f"python scripts/task.py {rc_cmd}")
    first_upload = release_check.split("      - name: Save the first attempt of a retried release check\n", 1)[1]
    first_upload, failure_upload = first_upload.split("      - name: Save release check failure diagnostics\n", 1)
    assert "if: always() && steps.attempt.outputs.retried == 'true'" in first_upload
    assert "uses: actions/upload-artifact@" in first_upload
    assert "name: release-check-first-attempt" in first_upload
    assert "path: .artifacts/browser-release-check-first-attempt/" in first_upload
    assert "include-hidden-files: true" in first_upload
    assert "if-no-files-found: ignore" in first_upload
    assert "retention-days: 7" in first_upload
    assert "if: always() && (failure() || cancelled())" in failure_upload
    assert "uses: actions/upload-artifact@" in failure_upload
    assert "name: release-check-failure-diagnostics" in failure_upload
    assert "path: .artifacts/browser/" in failure_upload
    assert "include-hidden-files: true" in failure_upload
    assert "if-no-files-found: ignore" in failure_upload
    assert "retention-days: 7" in failure_upload
    assert workflow_jobs["verify"].count("scripts/task.py verify") == 1, "verify is never retried"


def test_a_failed_release_check_rolls_back_only_when_the_schema_did_not_move():
    """SPEC-144: the previous image comes back automatically; a migration needs the manual script."""
    workflow_jobs = jobs()
    deploy, rollback = workflow_jobs["deploy"], workflow_jobs["rollback"]
    record = deploy.index("Wake production and record the running release")
    assert record < deploy.index("flyctl deploy --remote-only")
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


def test_verify_requires_a_new_version_for_a_changed_app_shell():
    """SPEC-173: a passed tree skips the tests but never this check, whose answer depends on the
    release tags too (#265); deploy needs a successful verify, so nothing ships before it."""
    verify_job = jobs()["verify"]
    checkout, step = verify_job.split("      - name: Require a new version for a changed app shell\n", 1)
    assert re.search(r"\n      - uses: actions/checkout@\S+ # \S+\n$", checkout), "the checkout is unconditional too"
    assert step.startswith("        run: python3 scripts/check_version.py\n      - "), "no condition on the step"
    assert "scripts/task.py verify\n" in step and "check_version.py" not in checkout
    assert "continue-on-error" not in verify_job
    assert "needs.verify.result == 'success'" in jobs()["deploy"]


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
    backup, keepalive = offsite.split("\n  backup:\n", 1)[1].split("\n  keep-schedules-enabled:\n", 1)
    blocks = {**jobs(), "offsite-backup": backup, "keep-schedules-enabled": keepalive}
    holders = {name for name, block in blocks.items() if "secrets.FLY_API_TOKEN" in block}
    assert holders == {"deploy", "rollback", "offsite-backup"}
    production = re.compile(r"^    environment:(?: production|\n      name: production\n      url: \S+)$", re.M)
    for name, block in blocks.items():
        assert bool(production.search(block)) == (name in holders), name
        assert ("environment:" in block) == (name in holders), name


def test_offsite_backup_keeps_every_scheduled_workflow_enabled():
    """SPEC-116: GitHub disables schedules after 60 days without a commit; re-enable them daily."""
    code = "\n".join(line for line in OFFSITE.splitlines() if not line.lstrip().startswith("#"))
    backup, keepalive = code.split("\n  keep-schedules-enabled:\n", 1)
    assert "actions: write" not in backup, "the job that touches production keeps read-only permissions"
    assert re.search(r"^    permissions:\n      actions: write$", keepalive, re.M)
    assert "needs:" not in keepalive, "the re-enable runs even when the backup fails"
    assert "GH_TOKEN: ${{ github.token }}" in keepalive and "secrets." not in keepalive
    assert 'gh api -X PUT "repos/$GITHUB_REPOSITORY/actions/workflows/$workflow/enable"' in keepalive
    assert "::warning::" in keepalive and "exit 1" not in keepalive, "a failed re-enable only warns"
    enabled = set(re.search(r"for workflow in ([^;]+);", keepalive).group(1).split())
    scheduled = {
        path.name
        for path in (ROOT / ".github" / "workflows").glob("*.yml")
        if re.search(r"^  schedule:$", path.read_text(encoding="utf-8"), re.M)
    }
    assert scheduled == enabled == {"offsite-backup.yml"}


def test_every_action_from_another_repository_is_pinned_to_a_commit():
    """SPEC-087/SPEC-148: a moved tag must not change what runs next to FLY_API_TOKEN or BACKUP_AGE_RECIPIENT.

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
