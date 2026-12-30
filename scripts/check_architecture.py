"""Executable architecture constraints for the backend, frontend, and project harness."""

import ast
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ROUTERS = ROOT / "backend" / "routers"
SERVICES = ROOT / "backend" / "services"
API_CONTRACT = ROOT / "unit_tests" / "api_contract.json"
MAIN_ROUTE_BUDGET = 0
# SPEC-163, SPEC-164: same-day goal rules and account import field patches are pure all the way
# down. Archive validation shares only root-level domain errors, fingerprints and retention limits.
PURE_RULE_MODULES = ("backend/race_result_rules.py", "backend/services/account_import_changes.py")
QUERY_FREE_MODULES = ("backend/race_result_rules.py", "backend/services/account_import_changes.py")
# SPEC-184: the modules at the backend root are the rules read models build on, so they never read
# through one. The report's model adapter sits above both.
READ_MODEL_ADAPTERS = ("report_llm.py",)
QUERY_LAYERS = ("backend.services", "sqlalchemy", "fastapi", "starlette")
sys.path.insert(0, str(ROOT))

from scripts import architecture_frontend as _frontend  # noqa: E402

CORE_DATA_FIELDS = _frontend.CORE_DATA_FIELDS
CORE_DATA_WRITER = _frontend.CORE_DATA_WRITER
CORE_DATA_DECLARATIONS = _frontend.CORE_DATA_DECLARATIONS
SESSION_FIELDS = _frontend.SESSION_FIELDS
SESSION_OWNER = _frontend.SESSION_OWNER
FUNCTION_LINE_LIMIT = _frontend.FUNCTION_LINE_LIMIT
COMPLEXITY_SCAN_DIRS = _frontend.COMPLEXITY_SCAN_DIRS
RATCHET_BASELINE = ROOT / "scripts" / "architecture_ratchet.json"

session_write_violations = _frontend.session_write_violations
core_data_violations = _frontend.core_data_violations
frontend_script_dependencies = _frontend.frontend_script_dependencies
frontend_coupling = _frontend.frontend_coupling
coupling_violations = _frontend.coupling_violations
frontend_function_lengths = _frontend.frontend_function_lengths
function_length_violations = _frontend.function_length_violations
load_order_violations = _frontend.load_order_violations
complexity_exemption_violations = _frontend.complexity_exemption_violations

def complexity_exemptions(roots: Path | Sequence[Path] | None = None) -> list[str]:
    """Run frontend checks against this facade's current root (including test overrides)."""
    scan_roots = tuple(ROOT / name for name in COMPLEXITY_SCAN_DIRS) if roots is None else roots
    return _frontend.complexity_exemptions(scan_roots)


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


def root_read_model_imports(backend: Path) -> list[str]:
    """Shared rules at the backend root that import a read model, which would point the layers back."""
    offenders = []
    for path in sorted(backend.glob("*.py")):
        if path.name in READ_MODEL_ADAPTERS:
            continue
        offenders += [f"{path.relative_to(ROOT).as_posix()} imports {name}" for name in sorted(project_dependencies(path))
                      if name == "backend.read_models" or name.startswith("backend.read_models.")]
    return offenders


def router_cross_imports(routers: Path) -> list[str]:
    """SPEC-090: a route module never imports another one.

    Shared HTTP helpers (``errors.py``, ``password_notices.py``, ``slots.py``) define no router and may be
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
    """Services and read models never reach HTTP or tool adapters, read models never reach services
    and root rules never reach read models; tools build no queries; routers never import each other."""
    for directory in (SERVICES, ROOT / "backend" / "read_models"):
        for path in sorted(directory.glob("*.py")):
            chain = forbidden_dependency_chain(path, ("fastapi", "starlette", "backend.routers", "backend.main", "backend.tools"))
            if chain:
                fail("domain/service dependency violation: " + " -> ".join(chain))
    for path in sorted((ROOT / "backend" / "read_models").glob("*.py")):
        chain = forbidden_dependency_chain(path, ("backend.services",))
        if chain:
            fail("read models must not depend on application services: " + " -> ".join(chain))
    for rule, offenders in (
        ("shared rules at the backend root must not depend on read models (SPEC-184)",
         root_read_model_imports(ROOT / "backend")),
        ("private helpers stay in their module (SPEC-140)", private_import_violations(ROOT / "backend")),
        ("tool adapters read through read models and never build queries",
         tool_query_violations(ROOT / "backend" / "tools")),
        ("router modules must not import each other", router_cross_imports(ROUTERS)),
    ):
        if offenders:
            fail(f"{rule}: {offenders[0]}")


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
    """Routers exist and never import backend.main."""
    if len(router_files) < 2:
        fail("backend/routers must contain a package and at least one route module")
    for path in router_files:
        if imports_backend_main(path):
            fail(f"{path.relative_to(ROOT)} must not import backend.main")


def _check_main_module() -> int:
    """backend/main.py only imports the app factory and owns no routes."""
    main_source = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    main_imports = imported_modules(ROOT / "backend" / "main.py")
    if main_imports != {"backend.app_factory"}:
        fail(
            "backend/main.py must remain a minimal ASGI entry point that only "
            f"imports backend.app_factory; found {sorted(main_imports)}"
        )
    main_routes = len(re.findall(r"(?m)^@app\.(?:get|post|put|delete|patch)\(", main_source))
    if main_routes > MAIN_ROUTE_BUDGET:
        fail(
            f"backend/main.py has {main_routes} routes; the ratcheted budget is "
            f"{MAIN_ROUTE_BUDGET}. Add new endpoints through a router."
        )
    return main_routes


def _check_api_routes() -> int:
    """No duplicate API routes and exactly the recorded contract."""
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
    return len(route_keys)


if __name__ == "__main__":
    main()
