"""Frontend ownership, coupling, load-order and complexity architecture checks."""

import io
import re
import tokenize
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# SPEC-094/095: core account data lives in the runtime/core-data.mjs store. Scripts read it
# through the read-only `coreData` view; only app-resources.js installs the store.
CORE_DATA_FIELDS = (
    "shoes", "retiredShoes", "monthlyMileages", "runningGoal", "stravaImports", "spendingSummary", "monthlySpending",
)
CORE_DATA_WRITER = "app-resources.js"
CORE_DATA_DECLARATIONS = "app-state.js"
# SPEC-109: the signed-in identity is written only by app-session.js (startAuthSession/endAuthSession).
SESSION_FIELDS = ("authToken", "currentUser", "authGeneration")
SESSION_OWNER = "app-session.js"
# Every JavaScript operator that writes its left side (=, +=, ||=, ??=, >>>=, ...), never ===, => or <=.
_ASSIGNMENT = r"(?:\*\*|&&|\|\||\?\?|<<|>>>?|[-+*/%&|^])?=(?![=>])"
_WRITE_AFTER = rf"\s*(?:{_ASSIGNMENT}|\+\+|--)"
_WRITE_BEFORE = r"(?:\+\+|--)\s*"


def session_write_violations(frontend: Path, scripts: list[str]) -> list[str]:
    """Assignments to the session identity outside its owner; a local of the same name is not it."""
    names = "|".join(SESSION_FIELDS)
    write = re.compile(rf"(?<![\w.$])({names}){_WRITE_AFTER}|{_WRITE_BEFORE}({names})\b")
    offenders = []
    for filename in scripts:
        if filename == SESSION_OWNER:
            continue
        lines = _code_lines(frontend / filename)
        source = "\n".join(code for _number, code, _line in lines)
        local = {name for name in SESSION_FIELDS if re.search(rf"\b(?:let|const|var)\s+{name}\b", source)}
        for number, code, line in lines:
            if any((match.group(1) or match.group(2)) not in local for match in write.finditer(code)):
                offenders.append(f"{filename}:{number}: {line.strip()}")
    return offenders
_MUTATING_METHODS = "push|pop|shift|unshift|splice|sort|reverse|fill|copyWithin"


def _code_lines(path: Path) -> list[tuple[int, str, str]]:
    """(number, code without a trailing // comment, original line) for each line."""
    lines = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        cut = re.search(r"(?:^|\s)//", line)
        code = line[:cut.start()] if cut and line[:cut.start()].count("'") % 2 == 0 else line
        lines.append((number, code, line))
    return lines


def core_data_violations(frontend: Path, scripts: list[str]) -> list[str]:
    """Writes to core data, or reads of the removed globals, outside their owners (SPEC-095)."""
    names = "|".join(CORE_DATA_FIELDS)
    writes: tuple[tuple[re.Pattern[str], set[str]], ...] = (
        # Replacing the view itself.
        (re.compile(rf"(?<![\w.$])coreData\s*{_ASSIGNMENT}"), {CORE_DATA_WRITER, CORE_DATA_DECLARATIONS}),
        # Writing a field or an element: coreData.shoes ||= x, coreData.runningGoal.version++
        (re.compile(rf"(?<![\w.$])coreData(?:\.\w+|\[[^\]\n]+\])+{_WRITE_AFTER}"), set()),
        # ++coreData.runningGoal.version, delete coreData.shoes
        (re.compile(rf"(?:{_WRITE_BEFORE}|(?<![\w.$])delete\s+)coreData\b"), set()),
        # In-place array mutation: coreData.shoes.sort(...)
        (re.compile(rf"(?<![\w.$])coreData\.\w+\.(?:{_MUTATING_METHODS})\("), set()),
        # Re-creating a global of the old name.
        (re.compile(rf"^(?:let|var|const)\s+(?:{names})\b"), set()),
    )
    bare = re.compile(rf"(?:(?<=\.\.\.)|(?<![\w$'\"/.\-]))({names})\b(?!\s*:(?!:))")
    offenders = []
    for filename in scripts:
        lines = _code_lines(frontend / filename)
        source = "\n".join(code for _number, code, _line in lines)
        # A name a script declares itself (local variable or parameter) is not the old global.
        local = {name for name in CORE_DATA_FIELDS if re.search(
            rf"(?:\b(?:let|const|var)\s+(?:\[[^\]]*)?\b{name}\b|\([^()]*\b{name}\b[^()]*\)\s*(?:=>|\{{)|\b{name}\s*=>)",
            source)}
        for number, code, line in lines:
            if any(pattern.search(code) and filename not in allowed for pattern, allowed in writes):
                offenders.append(f"{filename}:{number}: {line.strip()}")
                continue
            if any(match.group(1) not in local for match in bare.finditer(code)):
                offenders.append(f"{filename}:{number}: reads a removed global: {line.strip()}")
    return offenders


# SPEC-100: the classic scripts share one global scope, so a dependency between two of them is
# only a bare name. The ratchet records how many top-level names another script uses and which
# script pairs use each other; both may shrink, neither may grow.
RATCHET_BASELINE = ROOT / "scripts" / "architecture_ratchet.json"
COMPLEXITY_SCAN_DIRS = ("backend", "scripts", "unit_tests")
# Any comment directive that silences ruff's C901: explicit C901, bare noqa, file-level noqa, or
# ruff's own disable[...], ignore[...] and file-ignore[...] naming C901.
COMPLEXITY_EXEMPTION = re.compile(
    r"#\s*(?:(?:ruff|flake8)\s*:\s*)?noqa"
    r"(?:\s*:\s*(?:[A-Za-z]+\d+[\s,]+)*C901\b|(?!\s*:)(?:\s|$))"
    r"|#\s*ruff\s*:\s*(?:disable|ignore|file-ignore)\s*\[[^\]]*\bC901\b",
    re.IGNORECASE,
)
_TOP_LEVEL_DECLARATION = re.compile(
    r"^(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)|^(?:let|const|var|class)\s+([A-Za-z_$][\w$]*)", re.M)
_ANY_DECLARATION = re.compile(r"\b(?:function\s*\*?\s*|let\s+|const\s+|var\s+|class\s+)([A-Za-z_$][\w$]*)")
# A bare name or a spread (...name); a property access (hooks.render) is not a use of a global.
_IDENTIFIER = re.compile(r"(?:(?<=\.\.\.)|(?<![\w$.]))[A-Za-z_$][\w$]*")
# An object-literal key ({ render: ... }, , key: ...) names a property, not a global.
_OBJECT_KEY = re.compile(r"([{,]\s*)[A-Za-z_$][\w$]*(?=\s*:(?!:))")


def _script_code(path: Path) -> str:
    """A script without comments or object keys, so a name in prose or a property is not a dependency."""
    code = "\n".join(code for _number, code, _line in _code_lines(path))
    return _OBJECT_KEY.sub(r"\1", re.sub(r"/\*.*?\*/", " ", code, flags=re.S))


def frontend_script_dependencies(frontend: Path, scripts: list[str]) -> dict[tuple[str, str], set[str]]:
    """{(user, owner): names} for each top-level name a script uses from another script.

    A script that declares a name itself, at any depth, uses its own binding.
    """
    code = {filename: _script_code(frontend / filename) for filename in scripts}
    owners: dict[str, str] = {}
    for filename in scripts:
        for match in _TOP_LEVEL_DECLARATION.finditer(code[filename]):
            owners.setdefault(match.group(1) or match.group(2), filename)
    dependencies: dict[tuple[str, str], set[str]] = {}
    for filename in scripts:
        own = set(_ANY_DECLARATION.findall(code[filename]))
        for name in set(_IDENTIFIER.findall(code[filename])) - own:
            owner = owners.get(name)
            if owner is not None and owner != filename:
                dependencies.setdefault((filename, owner), set()).add(name)
    return dependencies


def frontend_coupling(frontend: Path, scripts: list[str]) -> dict[str, Any]:
    """The two ratcheted numbers: cross-script names and mutually dependent script pairs."""
    dependencies = frontend_script_dependencies(frontend, scripts)
    names: set[str] = set().union(*dependencies.values())
    mutual = sorted({tuple(sorted(pair)) for pair in dependencies if (pair[1], pair[0]) in dependencies})
    return {"cross_script_names": len(names), "mutual_pairs": [list(pair) for pair in mutual]}


def coupling_violations(measured: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Growth fails; so does an improvement the baseline has not recorded yet."""
    problems = []
    count, budget = measured["cross_script_names"], baseline["cross_script_names"]
    if count > budget:
        problems.append(f"{count} top-level names are used from another script; the budget is {budget}. "
                        "Pass the value in, or move the shared code into a runtime module.")
    elif count < budget:
        problems.append(f"only {count} top-level names are used from another script now; lower "
                        f"cross_script_names in {RATCHET_BASELINE.name} from {budget} to {count}.")
    allowed = {tuple(pair) for pair in baseline["mutual_pairs"]}
    current = {tuple(pair) for pair in measured["mutual_pairs"]}
    for first, second in sorted(current - allowed):
        problems.append(f"{first} and {second} now use each other; one of them must stop.")
    for first, second in sorted(allowed - current):
        problems.append(f"{first} and {second} no longer use each other; remove the pair from "
                        f"{RATCHET_BASELINE.name}.")
    return problems


# SPEC-111: frontend functions stay at most 80 lines; the longer ones that remain are recorded in the
# ratchet with their length, which may only shrink.
FUNCTION_LINE_LIMIT = 80
_FUNCTION_START = re.compile(r"^(?:export\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(")
_JS_LINE_NOISE = re.compile(
    r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`|`[^\n]*|//[^\n]*|/\*.*?\*/|/\*[^\n]*"
)


def _body_after_params(clean: str) -> str | None:
    """Slice after the matching `)` of a function's parameter list, or None if it spans lines."""
    depth = 0
    for index, ch in enumerate(clean):
        depth += (ch == "(") - (ch == ")")
        if depth == 0:
            return clean[index + 1:]
    return None


def _closes_on_declaration_line(line: str, paren_offset: int) -> bool:
    """True when a top-level function declaration opens and closes its body on the same line."""
    tail = _body_after_params(_JS_LINE_NOISE.sub("", line[paren_offset:]))
    if tail is None:
        return False
    depth = 0
    for ch in tail:
        depth += (ch == "{") - (ch == "}")
        if depth == 0 and ch == "}":
            return True
    return False


_CLASS_START = re.compile(r"^(?:export\s+)?class\s+([A-Za-z_$][\w$]*)")
_METHOD_START = re.compile(r"^  (?:(?:static|async|get|set)\s+)*\*?\s*(#?[A-Za-z_$][\w$]*)\s*\(.*\{$")
_ARROW_START = re.compile(
    r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\(.*\)|[A-Za-z_$][\w$]*)\s*=>\s*\{$")


def _method_and_arrow_lengths(lines: list[str]) -> dict[str, int]:
    """{name: lines} for each multi-line class method (``Class.method``) and top-level arrow function."""
    lengths = {}
    owner, name, closing, start = "", "", "", 0
    for number, line in enumerate(lines):
        if closing:
            if line.startswith(closing):
                lengths[name] = number - start + 1
                closing = ""
            continue
        if line.startswith("}"):
            owner = ""
        opened = _CLASS_START.match(line)
        if opened:
            owner = opened.group(1)
        method = _METHOD_START.match(line) if owner else None
        arrow = _ARROW_START.match(line)
        if method:
            name, closing, start = f"{owner}.{method.group(1)}", "  }", number
        elif arrow:
            name, closing, start = arrow.group(1), "}", number
    return lengths


def frontend_function_lengths(frontend: Path, files: list[str]) -> dict[str, int]:
    """{"file:function": lines} for each top-level function, class method and top-level arrow
    function, declaration to its closing brace."""
    lengths = {}
    for filename in files:
        lines = (frontend / filename).read_text(encoding="utf-8").splitlines()
        lengths.update({f"{filename}:{name}": size for name, size in _method_and_arrow_lengths(lines).items()})
        start, name = None, ""
        for number, line in enumerate(lines):
            match = _FUNCTION_START.match(line)
            if match and start is None:
                if _closes_on_declaration_line(line, match.end() - 1):
                    lengths[f"{filename}:{match.group(1)}"] = 1
                    continue
                start, name = number, match.group(1)
            if start is not None and line.startswith("}"):
                lengths[f"{filename}:{name}"] = number - start + 1
                start = None
    return lengths


def function_length_violations(lengths: dict[str, int], recorded: dict[str, int]) -> list[str]:
    """A new long function, or a recorded one growing, fails; shrinking must update the record."""
    problems = []
    for key, lines in sorted(lengths.items()):
        if lines > FUNCTION_LINE_LIMIT and key not in recorded:
            problems.append(f"{key} has {lines} lines (limit {FUNCTION_LINE_LIMIT}); split it into named steps.")
        elif key in recorded and lines > recorded[key]:
            problems.append(f"{key} grew from {recorded[key]} to {lines} lines; split it instead.")
        elif key in recorded and lines != recorded[key]:
            fix = "remove it from" if lines <= FUNCTION_LINE_LIMIT else f"set it to {lines} in"
            problems.append(f"{key} now has {lines} lines; {fix} long_functions in {RATCHET_BASELINE.name}.")
    for key in sorted(set(recorded) - set(lengths)):
        problems.append(f"{key} no longer exists; remove it from long_functions in {RATCHET_BASELINE.name}.")
    return problems


_TOP_LEVEL_CALL = re.compile(r"^(?:void\s+)?(([A-Za-z_$][\w$]*)(?:\.[\w$]+)*)\(", re.M)


def load_order_violations(frontend: Path, scripts: list[str]) -> list[str]:
    """SPEC-106: a statement that runs while a script loads may only call functions of scripts
    loaded before it (or itself), bare or through a namespace (SPEC-177); a later script's
    function or namespace does not exist yet."""
    code = {filename: _script_code(frontend / filename) for filename in scripts}
    owners: dict[str, int] = {}
    for index, filename in enumerate(scripts):
        for match in _TOP_LEVEL_DECLARATION.finditer(code[filename]):
            owners.setdefault(match.group(1) or match.group(2), index)
    problems = []
    for index, filename in enumerate(scripts):
        for match in _TOP_LEVEL_CALL.finditer(code[filename]):
            owner = owners.get(match.group(2))
            if owner is not None and owner > index:
                problems.append(f"{filename} calls {match.group(1)}() while loading, but {scripts[owner]} loads later")
    return problems


def _file_complexity_exemptions(path: Path, base: Path) -> list[str]:
    """Comment tokens in one Python file that silence ruff's C901 (threshold 9)."""
    source = path.read_text(encoding="utf-8")
    where = path.relative_to(base).as_posix()
    return [
        f"{where}:{token.start[0]}"
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and COMPLEXITY_EXEMPTION.search(token.string)
    ]


def complexity_exemptions(roots: Path | Sequence[Path] | None = None) -> list[str]:
    """Python comment lines that silence ruff's C901, i.e. functions above complexity 9."""
    directories = (
        [ROOT / name for name in COMPLEXITY_SCAN_DIRS]
        if roots is None
        else ([roots] if isinstance(roots, Path) else list(roots))
    )
    return [
        exemption
        for directory in directories
        for path in sorted(directory.rglob("*.py"))
        for exemption in _file_complexity_exemptions(path, directory.parent)
    ]


def complexity_exemption_violations(exemptions: list[str], budget: int) -> list[str]:
    """New C901-silencing comments fail; removing one lowers the recorded budget."""
    if len(exemptions) > budget:
        return [f"{len(exemptions)} Python lines silence C901 (budget {budget}): split the new one "
                f"instead of silencing C901 ({', '.join(exemptions)})."]
    if len(exemptions) < budget:
        return [f"only {len(exemptions)} Python lines silence C901 now; lower complexity_exemptions in "
                f"{RATCHET_BASELINE.name} from {budget} to {len(exemptions)}."]
    return []
