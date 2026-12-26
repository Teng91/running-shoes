"""Static Markdown links and feature-spec structure/traceability contracts."""

import ast
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

SPEC_SECTIONS = (
    "Problem",
    "Goals",
    "Non-goals",
    "Proposed design",
    "Security and data isolation",
    "Migration, rollout, and rollback",
    "Acceptance criteria",
    "Test traceability",
)


def prose(source: str) -> str:
    """Ignore fenced examples and inline code when looking for Markdown links."""
    lines = []
    fence = None
    for line in source.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None:
            lines.append(re.sub(r"`[^`]*`", "", line))
    return "\n".join(lines)


def heading_anchors(source: str) -> set[str]:
    counts: dict[str, int] = {}
    anchors = set()
    # Headings retain inline text; strip only formatting punctuation.
    for heading in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", source):
        slug = re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        number = counts.get(slug, 0)
        anchors.add(f"{slug}-{number}" if number else slug)
        counts[slug] = number + 1
    return anchors


def link_errors(root: Path, path: Path, source: str) -> list[str]:
    errors = []
    links = re.findall(r"\[[^\]]*\]\((?:<([^>]+)>|([^\s)]+))(?:\s+\"[^\"]*\")?\)", prose(source))
    links += [
        (value, "") for value in re.findall(r"(?m)^\s*\[[^]]+\]:\s*<?([^\s>]+)>?", prose(source))
    ]
    for first, second in links:
        target = first or second
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc:
            continue
        name = unquote(parsed.path)
        destination = (root / name.lstrip("/")) if name.startswith("/") else (path.parent / name)
        if not name:
            destination = path
        if not destination.exists():
            errors.append(f"{path.relative_to(root)}: broken local link {target}")
        elif parsed.fragment and destination.is_file() and destination.suffix == ".md":
            if unquote(parsed.fragment) not in heading_anchors(
                destination.read_text(encoding="utf-8")
            ):
                errors.append(f"{path.relative_to(root)}: missing heading anchor {target}")
    return errors


def named_test_exists(root: Path, reference: str) -> bool:
    """Resolve explicit Python nodes or literal Node test titles without executing tests."""
    filename, separator, test_name = reference.partition("::")
    path = (root / filename).resolve()
    if not separator or not path.is_relative_to(root.resolve()) or not path.is_file():
        return False
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return False
        names = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                names.add(node.name)
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                names.update(node.name + "::" + child.name for child in node.body
                             if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                             and child.name.startswith("test_"))
        return test_name.split("[", 1)[0] in names
    if path.suffix in {".cjs", ".mjs"}:
        titles = {match[1] for match in re.findall(
            r"(?m)^test\(\s*(['\"])(.*?)\1\s*,", source
        )}
        return test_name in titles
    return False


def spec_errors(root: Path, path: Path, source: str) -> list[str]:
    label = path.relative_to(root)
    sections = re.split(r"(?m)^## ", source)
    acceptance = next((part for part in sections if part.startswith("Acceptance criteria\n")), "")
    trace = next((part for part in sections if part.startswith("Test traceability\n")), "")
    number = int(path.name[:3])
    errors = _spec_header_errors(label, source, acceptance)
    errors += _traceability_file_errors(root, label, trace)
    if number >= 20:
        errors += _traced_criteria_errors(label, acceptance, trace)
    if number >= 23:
        errors += _named_test_errors(root, label, trace)
    return errors


def _spec_header_errors(label: Path, source: str, acceptance: str) -> list[str]:
    """Required sections, a valid status and Owner, checkbox criteria and a traceability table."""
    errors = [f"{label}: missing section {section}" for section in SPEC_SECTIONS
              if not re.search(r"(?m)^## " + re.escape(section) + r"\s*$", source)]
    status = re.search(
        r"(?m)^- 狀態：(Draft|Accepted|Implemented|Superseded)(?:（[^\n]*）)?\s*$", source
    )
    if not status:
        errors.append(f"{label}: missing or invalid status")
    if not re.search(r"(?m)^- Owner：\S.*$", source):
        errors.append(f"{label}: missing Owner")
    if not re.search(r"(?m)^- \[[ x]\] .+", acceptance):
        errors.append(f"{label}: acceptance criteria must contain checkboxes")
    if status and status[1] == "Implemented" and re.search(r"(?m)^- \[ \]", acceptance):
        errors.append(f"{label}: Implemented spec has unchecked acceptance criteria")
    return errors


def _traceability_file_errors(root: Path, label: Path, trace: str) -> list[str]:
    """Every file the traceability table names exists (bare names are searched in the usual folders)."""
    errors = []
    if not re.search(r"(?m)^\|.+\|.+\|", trace):
        errors.append(f"{label}: missing test traceability table")
    references = re.findall(r"(?<![\w/])(?:[\w.*-]+/)*[\w.*-]+\.(?:py|cjs|mjs|json|md)\b", trace)
    for reference in references:
        candidates = (
            [root / reference]
            if "/" in reference
            else [
                root / folder / reference
                for folder in ("unit_tests", "scripts", "frontend", "backend", "docs")
            ]
        )
        if not any(any(candidate.parent.glob(candidate.name)) for candidate in candidates):
            errors.append(f"{label}: missing traceability file {reference}")
    return errors


def _traced_criteria_errors(label: Path, acceptance: str, trace: str) -> list[str]:
    """SPEC-020 on: every criterion has a row, and each row names a test path or repository command."""
    ids = set(re.findall(r"(?m)^- \[[ x]\] (AC-\d+)：", acceptance))
    traced = set(re.findall(r"AC-\d+", trace))
    errors = [f"{label}: {criterion} has no traceability row" for criterion in sorted(ids - traced)]
    for row in trace.splitlines()[2:]:
        if (
            row.startswith("|")
            and "AC-" in row
            and not re.search(r"`(?:unit_tests/|(?:python3 )?scripts/)", row)
        ):
            errors.append(
                f"{label}: traceability row needs a test path or repository command: {row}"
            )
    return errors


def _named_test_errors(root: Path, label: Path, trace: str) -> list[str]:
    """SPEC-023 on: each acceptance row names at least one existing test."""
    errors = []
    for row in trace.splitlines():
        if not row.startswith("|") or "AC-" not in row:
            continue
        named = re.findall(r"`(unit_tests/[^`]+::[^`]+)`", row)
        if not named:
            errors.append(f"{label}: acceptance row needs a named test: {row}")
        for reference in named:
            if not named_test_exists(root, reference):
                errors.append(f"{label}: missing named test {reference}")
    return errors


# SPEC-053: every module must be findable from the README tree, and every
# application module must be placed somewhere in the SDD.
README_TREE_MODULES = (
    "backend/**/*.py",
    "frontend/app*.js",
    "frontend/runtime/*.mjs",
    "scripts/*.py",
    "scripts/*.cjs",
    "scripts/*.sql",
)
SDD_MODULES = ("backend/**/*.py", "frontend/app*.js", "frontend/runtime/*.mjs")


def repository_modules(root: Path, patterns: tuple[str, ...]) -> list[str]:
    modules = set()
    for pattern in patterns:
        for path in root.glob(pattern):
            if path.is_file() and "__pycache__" not in path.parts and path.name != "__init__.py":
                modules.add(path.relative_to(root).as_posix())
    return sorted(modules)


def readme_tree_paths(readme: str) -> set[str]:
    """Paths listed in the README "目錄結構" tree; directories keep a trailing slash."""
    section = readme.split("## 目錄結構", 1)[1] if "## 目錄結構" in readme else ""
    block = re.search(r"```\n(.*?)```", section, re.DOTALL)
    paths: set[str] = set()
    stack: list[str] = []
    for line in (block[1] if block else "").splitlines():
        marker = re.search(r"[├└]── ", line)
        if not marker:
            continue
        depth = marker.start() // 4
        name = re.split(r"[\s#]", line[marker.end():], maxsplit=1)[0]
        del stack[depth:]
        stack.append(name.rstrip("/"))
        paths.add("/".join(stack) + ("/" if name.endswith("/") else ""))
    return paths


ENVIRONMENT_NAME = re.compile(r"[A-Z][A-Z0-9_]+")


def _environment_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and ENVIRONMENT_NAME.fullmatch(node.value):
        return node.value
    return None


def _environment_reads(node: ast.AST, helpers: set[str]) -> list[str]:
    """UPPER_SNAKE names read by ``<mapping>.get("X")``, ``<mapping>["X"]`` or a module helper call."""
    if isinstance(node, ast.Subscript):
        candidates = [node.slice]
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"get", "getenv"}:
        candidates = node.args[:1]
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in helpers:
        candidates = node.args
    else:
        return []
    return [name for name in map(_environment_name, candidates) if name]


def settings_environment_variables(root: Path) -> list[str]:
    """Environment variable names that ``backend/settings.py`` reads, through any mapping or module helper."""
    tree = ast.parse((root / "backend" / "settings.py").read_text(encoding="utf-8"))
    helpers = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    return sorted({name for node in ast.walk(tree) for name in _environment_reads(node, helpers)})


def environment_errors(root: Path, readme: str) -> list[str]:
    """Every environment variable ``backend/settings.py`` reads is documented in README."""
    return [f"README.md: environment variable {name} read by backend/settings.py is undocumented"
            for name in settings_environment_variables(root)
            if f"`{name}`" not in readme and f"{name}=" not in readme]


def unplaced_modules(modules: list[str], architecture: str) -> list[str]:
    """Modules the SDD does not name. Several folders hold a file of the same name (`goals.py`,
    `errors.py`); such a module counts only on a line that names its folder too (SPEC-177)."""
    names = Counter(module.rsplit("/", 1)[-1] for module in modules)
    missing = []
    for module in modules:
        folder, name = module.rsplit("/", 1)
        named = re.compile(rf"(?<![\w.-]){re.escape(name)}")
        lines = [line for line in architecture.splitlines() if named.search(line)]
        if names[name] > 1:
            lines = [line for line in lines if f"{folder.rsplit('/', 1)[-1]}/" in line]
        if not lines:
            missing.append(module)
    return missing


def inventory_errors(root: Path) -> list[str]:
    readme = (root / "README.md").read_text(encoding="utf-8")
    errors = environment_errors(root, readme)
    listed = readme_tree_paths(readme)
    if not listed:
        return ["README.md: the 目錄結構 tree is missing"]
    for module in repository_modules(root, README_TREE_MODULES):
        if module not in listed:
            errors.append(f"README.md: 目錄結構 does not list {module}")
    for entry in sorted(listed):
        if not (root / entry.rstrip("/")).exists():
            errors.append(f"README.md: 目錄結構 lists a path that does not exist: {entry}")
    architecture = (root / "docs" / "architecture.md").read_text(encoding="utf-8")
    for module in unplaced_modules(repository_modules(root, SDD_MODULES), architecture):
        errors.append(f"docs/architecture.md: the SDD does not place {module}")
    return errors


def document_errors(root: Path) -> list[str]:
    paths = [
        root / name
        for name in (
            "README.md",
            "AGENTS.md",
            "CLAUDE.md",
            "CHANGELOG.md",
            "SECURITY.md",
            ".github/pull_request_template.md",
        )
    ]
    paths += sorted((root / "docs").rglob("*.md"))
    errors = []
    for path in paths:
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        errors.extend(link_errors(root, path, source))
        if path.parent == root / "docs" / "specs" and re.match(r"\d{3}-.*\.md$", path.name):
            errors.extend(spec_errors(root, path, source))
    return errors


def api_reference_errors(root: Path) -> list[str]:
    """Every route in the API contract is documented in README as `METHOD /path` (SPEC-058).

    A route matches only when the backtick closes or a query string follows, so
    documenting `GET /api/runs/summary` never stands in for `GET /api/runs`.
    """
    contract = json.loads((root / "unit_tests" / "api_contract.json").read_text(encoding="utf-8"))
    readme = (root / "README.md").read_text(encoding="utf-8")
    return [
        f"README.md: API 一覽 does not document {route}"
        for route in contract
        if not re.search("`" + re.escape(route) + r"(?:`|\?)", readme)
    ]
