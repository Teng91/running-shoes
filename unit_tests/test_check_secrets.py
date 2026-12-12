"""Unit tests for scripts/check_secrets.py credential scanning rules."""

import pytest

from scripts import check_secrets


def _synthetic_secrets() -> list[tuple[str, str, str]]:
    """Build synthetic credential fixtures at runtime so this test file never trips the scanner."""
    pem_end = "PRIVATE KEY-----"
    return [
        ("pem-generic", "private key", "-----BEGIN " + pem_end),
        ("pem-rsa", "private key", "-----BEGIN " + "RSA " + pem_end),
        ("pem-ec", "private key", "-----BEGIN " + "EC " + pem_end),
        ("pem-openssh", "private key", "-----BEGIN " + "OPENSSH " + pem_end),
        ("age-upper", "age private key", "AGE-SECRET-KEY-" + "1" + "Q" * 58),
        ("age-lower", "age private key", "age-secret-key-" + "1" + "q" * 58),
        ("fly-v1-fm2", "Fly.io token", "Fly" + "V1 fm2_" + "A" * 24),
        ("fly-v1-fm1r", "Fly.io token", "Fly" + "V1 fm1r_" + "B" * 24),
        ("fly-fo1", "Fly.io token", "fo1" + "_" + "a" * 32),
        ("github-ghp", "GitHub token", "ghp" + "_" + "a" * 36),
        ("github-gho", "GitHub token", "gho" + "_" + "b" * 36),
        ("github-ghu", "GitHub token", "ghu" + "_" + "c" * 36),
        ("github-ghs", "GitHub token", "ghs" + "_" + "d" * 36),
        ("github-ghr", "GitHub token", "ghr" + "_" + "e" * 36),
        ("github-fine-grained-pat", "GitHub fine-grained PAT", "github_" + "pat_" + "A" * 22 + "_" + "B" * 59),
        ("openrouter", "OpenRouter key", "sk-or-" + "v1-" + "a" * 32),
    ]


_SYNTHETIC_CASES = [
    pytest.param(label, sample, id=case_id)
    for case_id, label, sample in _synthetic_secrets()
]


def test_every_secret_pattern_has_regression_coverage():
    covered = {label for _case_id, label, _sample in _synthetic_secrets()}
    assert covered == set(check_secrets.PATTERNS)


@pytest.mark.parametrize(("expected_label", "sample"), _SYNTHETIC_CASES)
def test_scan_files_detects_each_credential_format(tmp_path, expected_label, sample):
    leaked = tmp_path / "leaked.txt"
    leaked.write_text(f"TOKEN={sample}\n", encoding="utf-8")

    findings = check_secrets.scan_files([leaked], root=tmp_path)

    assert findings == [f"leaked.txt: possible {expected_label}"]


def test_scan_files_allows_benign_references_and_public_keys(tmp_path):
    clean = tmp_path / "docs.md"
    clean.write_text(
        "\n".join(
            [
                "BACKUP_AGE_RECIPIENT=" + "age1" + "q" * 58,
                "FLY_API_TOKEN starts with FlyV1 ",
                "Never commit AGE-SECRET-KEY or fo1_short or github_pat_short.",
                "Placeholder keys: ghp_short, sk-or-v1-short",
            ]
        ),
        encoding="utf-8",
    )

    assert check_secrets.scan_files([clean], root=tmp_path) == []


def test_scan_files_skips_unreadable_paths(tmp_path):
    missing = tmp_path / "deleted.txt"

    assert check_secrets.scan_files([missing], root=tmp_path) == []


def test_main_passes_and_calls_tracked_files_once(tmp_path, monkeypatch, capsys):
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_text("hello world\n", encoding="utf-8")
    second.write_text("safe config\n", encoding="utf-8")
    calls = 0

    def fake_tracked_files():
        nonlocal calls
        calls += 1
        return [first, second]

    monkeypatch.setattr(check_secrets, "ROOT", tmp_path)
    monkeypatch.setattr(check_secrets, "tracked_files", fake_tracked_files)

    check_secrets.main()

    assert calls == 1
    assert capsys.readouterr().out.strip() == "Secret scan passed: 2 repository files checked."


def test_main_fails_with_nonzero_exit_when_secret_found(tmp_path, monkeypatch, capsys):
    leaked = tmp_path / "nested" / "env.txt"
    leaked.parent.mkdir()
    leaked.write_text("AGE_KEY=" + "AGE-SECRET-KEY-" + "1" + "Z" * 58 + "\n", encoding="utf-8")

    monkeypatch.setattr(check_secrets, "ROOT", tmp_path)
    monkeypatch.setattr(check_secrets, "tracked_files", lambda: [leaked])

    with pytest.raises(SystemExit) as exc_info:
        check_secrets.main()

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "Secret scan failed:" in err
    assert "possible age private key" in err
    assert "env.txt" in err
