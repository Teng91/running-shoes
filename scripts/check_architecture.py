"""Executable architecture constraints for the modular backend."""

import ast
import io
import json
import re
import sys
import tokenize
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ROUTERS = ROOT / "backend" / "routers"
SERVICES = ROOT / "backend" / "services"
API_CONTRACT = ROOT / "unit_tests" / "api_contract.json"
MAIN_ROUTE_BUDGET = 0
# SPEC-163, SPEC-164: the same-day goal rule is pure all the way down. The import field patches
# themselves import no service, database or HTTP module; the archive contract they read takes its
# caps from services.retention, so their check stops at their own imports.
PURE_RULE_MODULES = ("backend/race_result_rules.py",)
QUERY_FREE_MODULES = ("backend/race_result_rules.py", "backend/services/account_import_changes.py")
QUERY_LAYERS = ("backend.services", "sqlalchemy", "fastapi", "starlette")
sys.path.insert(0, str(ROOT))


def fail(message: str) -> None:
    print(f"Architecture check failed: {message}", file=sys.stderr)
    raise SystemExit(1)


def imports_backend_main(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name == "backend.main" for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.module == "backend" and any(alias.name == "main" for alias in node.names):
                return True
            if node.module == "backend.main":
                return True
    return False


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def project_dependencies(path: Path) -> set[str]:
    """Resolve imported submodules as well as relative/from-package imports."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = list(path.relative_to(ROOT).with_suffix("").parts[:-1])
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = ".".join(package[:len(package) - node.level + 1] + ([base] if base else []))
            if base:
                modules.add(base)
                for alias in node.names:
                    candidate = base + "." + alias.name
                    if module_path(candidate) is not None:
                        modules.add(candidate)
    return modules


def module_path(name: str) -> Path | None:
    if not name.startswith("backend"):
        return None
    relative = ROOT.joinpath(*name.split("."))
    for path in (relative.with_suffix(".py"), relative / "__init__.py"):
        if path.is_file():
            return path
    return None


def forbidden_dependency_chain(start: Path, forbidden: tuple[str, ...]) -> list[str] | None:
    """Find a direct or transitive forbidden dependency, retaining its explanation."""
    queue = [(start, [start.relative_to(ROOT).as_posix()])]
    visited: set[Path] = set()
    while queue:
        path, chain = queue.pop(0)
        if path in visited:
            continue
        visited.add(path)
        for name in sorted(project_dependencies(path)):
            if any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden):
                return [*chain, name]
            dependency = module_path(name)
            if dependency is not None:
                queue.append((dependency, [*chain, name]))
    return None


def pure_module_violations() -> list[str]:
    """Pure rules reach no service even transitively; query-free modules import none themselves."""
    missing = [relative for relative in dict.fromkeys((*PURE_RULE_MODULES, *QUERY_FREE_MODULES))
               if not (ROOT / relative).is_file()]
    if missing:
        # A renamed or removed module names itself instead of failing with a FileNotFoundError traceback.
        return [f"{relative} no longer exists; update PURE_RULE_MODULES/QUERY_FREE_MODULES" for relative in missing]
    offenders = []
    for relative in PURE_RULE_MODULES:
        chain = forbidden_dependency_chain(ROOT / relative, ("backend.services", "fastapi", "starlette"))
        if chain:
            offenders.append(" -> ".join(chain))
    for relative in QUERY_FREE_MODULES:
        offenders += [f"{relative} imports {name}" for name in sorted(project_dependencies(ROOT / relative))
                      if any(name == layer or name.startswith(layer + ".") for layer in QUERY_LAYERS)]
    return offenders


def _is_private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _dotted_name(node: ast.expr) -> str | None:
    """``a.b.c`` for a chain of plain attribute accesses on a name, else ``None``."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([node.id, *reversed(parts)])


def _is_backend(name: str) -> bool:
    return name == "backend" or name.startswith("backend.")


def _from_import_bindings(node: ast.ImportFrom, package: list[str]) -> tuple[dict[str, str], list[str]]:
    """``from backend.x import y [as z]`` (or relative): bound modules, plus underscore names imported."""
    base = node.module or ""
    if node.level:
        base = ".".join(package[:len(package) - node.level + 1] + ([base] if base else []))
    if not _is_backend(base):
        return {}, []
    private = [alias.name for alias in node.names if _is_private(alias.name)]
    modules = {alias.asname or alias.name: f"{base}.{alias.name}" for alias in node.names
               if not _is_private(alias.name) and module_path(f"{base}.{alias.name}") is not None}
    return modules, private


def _imported_backend_modules(tree: ast.AST, package: list[str]) -> tuple[dict[str, str], list[tuple[int, str]]]:
    """Local name -> resolved ``backend...`` path it binds, plus any underscore names imported."""
    bindings: dict[str, str] = {}
    private_imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            modules, private = _from_import_bindings(node, package)
            bindings.update(modules)
            private_imports += [(node.lineno, name) for name in private]
        elif isinstance(node, ast.Import):
            # ``import backend.auth`` binds ``backend``, so its calls spell the full dotted path.
            bindings.update((alias.asname, alias.name) if alias.asname else (alias.name.split(".")[0],) * 2
                            for alias in node.names if _is_backend(alias.name))
    return bindings, private_imports


def private_import_violations(backend: Path) -> list[str]:
    """SPEC-140: an underscore name is its module's own; another module imports a public one.

    Imported modules are resolved to their real ``backend...`` path, so sub-packages, relative
    imports, ``as`` aliases and full dotted calls (``backend.auth._x()``) are all checked.
    """
    offenders = []
    for path in sorted(backend.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        where = path.relative_to(ROOT).as_posix()
        package = list(path.relative_to(ROOT).with_suffix("").parts[:-1])
        bindings, private_imports = _imported_backend_modules(tree, package)
        found = [(lineno, 0, f"{where}:{lineno} imports {name}") for lineno, name in private_imports]
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Attribute) and _is_private(node.attr)):
                continue
            dotted = _dotted_name(node.value)
            if dotted is None:
                continue
            head, _, rest = dotted.partition(".")
            if head not in bindings:
                continue
            target = module_path(bindings[head] + (f".{rest}" if rest else ""))
            if target is not None and target.resolve() != path.resolve():
                found.append((node.lineno, node.col_offset, f"{where}:{node.lineno} uses {dotted}.{node.attr}"))
        offenders += [message for *_, message in sorted(found)]
    return offenders


def tool_query_violations(tools: Path) -> list[str]:
    """Agent tools are thin adapters: a ``.query(...)`` call belongs in a read model."""
    offenders = []
    for path in sorted(tools.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "query":
                offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    return offenders


def router_cross_imports(routers: Path) -> list[str]:
    """SPEC-090: a route module never imports another one.

    Shared HTTP helpers (``errors.py``, ``password_notices.py``) define no router and may be
    imported by any route module.
    """
    route_modules = {
        path.stem for path in routers.glob("*.py")
        if re.search(r"^router = APIRouter\(", path.read_text(encoding="utf-8"), re.M)
    }
    offenders = []
    for path in sorted(routers.glob("*.py")):
        for name in sorted(project_dependencies(path)):
            parts = name.split(".")
            if parts[:2] == ["backend", "routers"] and len(parts) > 2 and parts[2] in route_modules:
                offenders.append(f"{path.name} -> {name}")
    return offenders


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


def check_feature_boundaries() -> None:
    """Backend layering, then the frontend rules and the ratchet (SPEC-100)."""
    _check_router_mutations()
    _check_domain_dependencies()
    for offender in pure_module_violations():
        fail(f"pure rules and import patches reach no service, database or HTTP module (SPEC-164): {offender}")
    frontend = ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    _check_frontend_ownership(frontend, manifest)
    _check_frontend_state(frontend, manifest["scripts"])
    baseline = json.loads(RATCHET_BASELINE.read_text(encoding="utf-8"))
    problems = coupling_violations(frontend_coupling(frontend, manifest["scripts"]), baseline)
    problems += complexity_exemption_violations(complexity_exemptions(),
                                                baseline["complexity_exemptions"])
    lengths = frontend_function_lengths(frontend, manifest["scripts"] + manifest["modules"])
    problems += function_length_violations(lengths, baseline["long_functions"])
    if problems:
        fail("architecture ratchet (SPEC-100): " + " ".join(problems))


_MUTATION_METHODS = {"commit", "rollback", "add", "add_all", "flush", "execute", "update", "delete"}


def _check_router_mutations() -> None:
    """Feature routers delegate every write to an application service."""
    # Every feature router: shared helpers define no route and are checked like the rest.
    for path in sorted(ROUTERS.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _MUTATION_METHODS
                and not (isinstance(node.func.value, ast.Name) and node.func.value.id == "router")
            ):
                fail(f"{path.relative_to(ROOT)} must delegate mutations to application services")


def _check_domain_dependencies() -> None:
    """Services and read models never reach HTTP or tool adapters; read models never reach services;
    tools never build queries; routers never import each other."""
    for directory in (SERVICES, ROOT / "backend" / "read_models"):
        for path in sorted(directory.glob("*.py")):
            chain = forbidden_dependency_chain(path, ("fastapi", "starlette", "backend.routers", "backend.main", "backend.tools"))
            if chain:
                fail("domain/service dependency violation: " + " -> ".join(chain))
    for path in sorted((ROOT / "backend" / "read_models").glob("*.py")):
        chain = forbidden_dependency_chain(path, ("backend.services",))
        if chain:
            fail("read models must not depend on application services: " + " -> ".join(chain))
    for offender in private_import_violations(ROOT / "backend"):
        fail(f"private helpers stay in their module (SPEC-140): {offender}")
    for offender in tool_query_violations(ROOT / "backend" / "tools"):
        fail(f"tool adapters read through read models and never build queries: {offender}")
    for offender in router_cross_imports(ROUTERS):
        fail(f"router modules must not import each other: {offender}")


def _check_frontend_ownership(frontend: Path, manifest: dict[str, Any]) -> None:
    """One owner per lifecycle reset; native runtime modules stay DOM and transport independent."""
    owners: dict[str, str] = {}
    for filename in manifest["scripts"]:
        source = (frontend / filename).read_text(encoding="utf-8")
        for name in re.findall(r"registerFeatureReset\('([^']+)'", source):
            if name in owners:
                fail(f"duplicate frontend lifecycle owner {name}: {owners[name]}, {filename}")
            owners[name] = filename
    for filename in manifest["modules"]:
        source = (frontend / filename).read_text(encoding="utf-8")
        if re.search(
            r"\b(?:document|window|localStorage|sessionStorage|indexedDB|navigator|location|"
            r"BroadcastChannel|XMLHttpRequest|WebSocket|fetch)\b",
            source,
        ):
            fail(f"native runtime module must remain DOM/transport independent: {filename}")


def _check_frontend_state(frontend: Path, scripts: list[str]) -> None:
    """Core data and the session identity have single writers; load-time calls go to earlier scripts."""
    for offender in core_data_violations(frontend, scripts):
        fail(f"core data is read through coreData and written only by applyCoreResource() in {CORE_DATA_WRITER}: "
             f"{offender}")
    for offender in session_write_violations(frontend, scripts):
        fail(f"the session identity is written only through {SESSION_OWNER} (SPEC-109): {offender}")
    for problem in load_order_violations(frontend, scripts):
        fail(f"frontend load order (SPEC-106): {problem}")


def iter_routes(routes):
    """Flatten FastAPI's deferred included-router entries."""
    for route in routes:
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            yield from iter_routes(original_router.routes)
        else:
            yield route


def main() -> None:
    check_feature_boundaries()
    router_files = sorted(ROUTERS.glob("*.py"))
    _check_entry_points(router_files)
    main_routes = _check_main_module()
    route_count = _check_api_routes()
    print(
        "Architecture constraints passed: "
        f"{len(router_files) - 1} router modules, {route_count} API method/path pairs, "
        f"{main_routes}/{MAIN_ROUTE_BUDGET} routes remaining in main."
    )


def _check_entry_points(router_files: list[Path]) -> None:
    """Routers exist and never import backend.main; services never import FastAPI or routers."""
    if len(router_files) < 2:
        fail("backend/routers must contain a package and at least one route module")
    for path in router_files:
        if imports_backend_main(path):
            fail(f"{path.relative_to(ROOT)} must not import backend.main")
    for path in sorted(SERVICES.glob("*.py")):
        forbidden = {
            module
            for module in imported_modules(path)
            if module in {"fastapi", "backend.main"}
            or module.startswith(("fastapi.", "backend.routers"))
        }
        if forbidden:
            fail(
                f"{path.relative_to(ROOT)} crosses service boundaries: "
                f"{', '.join(sorted(forbidden))}"
            )


def _check_main_module() -> int:
    """backend/main.py only imports the app factory, restores no aliases and owns no routes."""
    main_source = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    main_imports = imported_modules(ROOT / "backend" / "main.py")
    if main_imports != {"backend.app_factory"}:
        fail(
            "backend/main.py must remain a minimal ASGI entry point that only "
            f"imports backend.app_factory; found {sorted(main_imports)}"
        )
    forbidden_compatibility_names = {
        "register", "create_shoe", "create_run", "seed_default_data", "lifespan",
    }
    main_tree = ast.parse(main_source)
    assigned_names = {
        target.id
        for node in ast.walk(main_tree)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        for target in (
            node.targets if isinstance(node, ast.Assign) else [node.target]
        )
        if isinstance(target, ast.Name)
    }
    leaked_aliases = sorted(assigned_names & forbidden_compatibility_names)
    if leaked_aliases:
        fail(f"backend/main.py restored compatibility aliases: {leaked_aliases}")
    main_routes = len(re.findall(r"(?m)^@app\.(?:get|post|put|delete|patch)\(", main_source))
    if main_routes > MAIN_ROUTE_BUDGET:
        fail(
            f"backend/main.py has {main_routes} routes; the ratcheted budget is "
            f"{MAIN_ROUTE_BUDGET}. Add new endpoints through a router."
        )
    return main_routes


_REQUIRED_API_PATHS = {
    "/api/auth/register",
    "/api/running-goal",
    "/api/monthly-mileage",
    "/api/agent/chat/stream",
    "/api/reports/generate",
    "/api/analytics/dashboard",
    "/api/shoes/{shoe_id}/analytics",
    "/api/export",
    "/api/export/account",
    "/api/spending/monthly",
}


def _check_api_routes() -> int:
    """No duplicate API routes, the recorded contract, and every required router registered."""
    from backend.main import app

    routes = list(iter_routes(app.routes))
    route_keys = [
        (method, route.path)
        for route in routes
        for method in getattr(route, "methods", set())
        if route.path.startswith("/api/")
    ]
    duplicates = sorted(key for key, count in Counter(route_keys).items() if count > 1)
    if duplicates:
        rendered = ", ".join(f"{method} {path}" for method, path in duplicates)
        fail(f"duplicate API routes found: {rendered}")

    actual_contract = sorted(f"{method} {path}" for method, path in route_keys)
    expected_contract = json.loads(API_CONTRACT.read_text(encoding="utf-8"))
    if actual_contract != expected_contract:
        added = sorted(set(actual_contract) - set(expected_contract))
        removed = sorted(set(expected_contract) - set(actual_contract))
        fail(f"API contract changed; added={added}, removed={removed}")

    api_paths = {route.path for route in routes if getattr(route, "path", "").startswith("/api/")}
    if not _REQUIRED_API_PATHS.issubset(api_paths):
        fail("the analytics/export/spending routers are not fully registered on the FastAPI app")
    return len(route_keys)


if __name__ == "__main__":
    main()
