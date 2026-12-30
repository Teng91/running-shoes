"""Executable dependency direction, including transitive and relative imports."""

from scripts import check_architecture
from scripts.build_frontend import frontend_outputs

_ASSIGNMENT_OPERATORS = (
    "=", "+=", "-=", "*=", "/=", "%=", "**=", "&&=", "||=", "??=", "&=", "|=", "^=", "<<=", ">>=", ">>>=",
)


def test_transitive_service_dependency_is_detected(tmp_path, monkeypatch):
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    services = tmp_path / "backend" / "services"
    services.mkdir(parents=True)
    service = services / "imports.py"
    service.write_text("from .. import parser\n", encoding="utf-8")
    (tmp_path / "backend" / "parser.py").write_text(
        "from fastapi import HTTPException\n", encoding="utf-8"
    )
    chain = check_architecture.forbidden_dependency_chain(service, ("fastapi",))
    assert chain == ["backend/services/imports.py", "backend.parser", "fastapi"]


def test_domain_service_graph_has_no_http_or_ai_adapter_dependencies():
    check_architecture.check_feature_boundaries()


def test_generated_frontend_is_exactly_reproducible():
    for path, expected in frontend_outputs().items():
        assert path.read_text(encoding="utf-8") == expected, path


def test_reports_depend_on_read_models_not_tool_serialization():
    path = check_architecture.ROOT / "backend" / "read_models" / "report_snapshot.py"
    assert check_architecture.forbidden_dependency_chain(path, ("backend.tools",)) is None


def test_route_modules_never_import_each_other(tmp_path, monkeypatch):
    """SPEC-090: shared HTTP helpers may be imported; another route module may not."""
    assert check_architecture.router_cross_imports(check_architecture.ROUTERS) == []
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    routers = tmp_path / "backend" / "routers"
    routers.mkdir(parents=True)
    (routers / "first.py").write_text("router = APIRouter()\n", encoding="utf-8")
    (routers / "helpers.py").write_text("def shared():\n    return 1\n", encoding="utf-8")
    (routers / "second.py").write_text(
        "from backend.routers.helpers import shared\nfrom backend.routers.first import router as other\n"
        "router = APIRouter()\n", encoding="utf-8")
    assert check_architecture.router_cross_imports(routers) == ["second.py -> backend.routers.first"]


def test_routers_delegate_every_database_query():
    """v4.7.2: HTTP adapters call read models or services; none builds its own query."""
    from pathlib import Path

    offenders = [
        f"{path.name}:{number}"
        for path in sorted(Path("backend/routers").glob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if ".query(" in line or ".execute(" in line
    ]
    assert offenders == []


def test_core_data_is_read_through_the_view_and_written_only_by_the_bridge(tmp_path):
    """SPEC-094/095: scripts read coreData.<field>; only app-resources.js installs and feeds the store."""
    import json

    frontend = check_architecture.ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    assert check_architecture.core_data_violations(frontend, manifest["scripts"]) == []
    assert "runtime/core-data.mjs" in manifest["modules"]

    (tmp_path / "app-state.js").write_text("let coreData = Object.freeze({ shoes: [] });\n", encoding="utf-8")
    (tmp_path / "app-resources.js").write_text("function useCoreDataStore(store) { coreData = store.view; }\n",
                                               encoding="utf-8")
    (tmp_path / "app-feature.js").write_text(
        "coreData = {};\n"
        "coreData.runningGoal.version = 2;\n"
        "coreData.shoes.sort(byDate);\n"
        "let shoes = [];\n"
        "const total = coreData.shoes.length; if (coreData.shoes === other) show([...coreData.shoes]);\n"
        "const view = { shoes: [], runningGoal: coreData.runningGoal };\n"
        "// coreData = {} in a comment is fine\n",
        encoding="utf-8")
    (tmp_path / "app-local.js").write_text(
        "function draw(shoes) { return shoes.map(shoe => shoe.id); }\n"
        "const picks = list.filter(retiredShoes => retiredShoes.id);\n",
        encoding="utf-8")
    offenders = check_architecture.core_data_violations(
        tmp_path, ["app-state.js", "app-resources.js", "app-feature.js", "app-local.js"])
    assert [line.split(":")[:2] for line in offenders] == [
        ["app-feature.js", "1"], ["app-feature.js", "2"], ["app-feature.js", "3"], ["app-feature.js", "4"]]

    (tmp_path / "app-reader.js").write_text("function count() { return shoes.length; }\n", encoding="utf-8")
    assert check_architecture.core_data_violations(tmp_path, ["app-reader.js"]) == [
        "app-reader.js:1: reads a removed global: function count() { return shoes.length; }"]


def test_every_write_operator_on_core_data_is_rejected(tmp_path):
    """TENG-76: logical assignment, ++/-- and delete write core data as much as `=` does."""
    writes = [
        *(f"coreData.shoes {operator} value;" for operator in _ASSIGNMENT_OPERATORS),
        "coreData ||= {};",
        "coreData.runningGoal.version++;",
        "coreData.shoes[0].count --;",
        "++coreData.runningGoal.version;",
        "if (ready) --coreData.runningGoal.version;",
        "delete coreData.shoes;",
        "delete coreData.runningGoal?.version;",
    ]
    (tmp_path / "app-writes.js").write_text("\n".join(writes) + "\n", encoding="utf-8")
    assert check_architecture.core_data_violations(tmp_path, ["app-writes.js"]) == [
        f"app-writes.js:{number}: {line}" for number, line in enumerate(writes, 1)]

    (tmp_path / "app-reads.js").write_text(
        "if (coreData.shoes === other || coreData.shoes == null || coreData.shoes !== other) go();\n"
        "if (coreData.runningGoal.version <= 2 || coreData.runningGoal.version >= 1) go();\n"
        "const list = coreData.shoes || []; const goal = coreData.runningGoal ?? null;\n"
        "const both = coreData.shoes && (count = 1);\n"
        "const sum = total + +coreData.runningGoal.version - -coreData.runningGoal.version;\n"
        "delete cache[coreData.runningGoal.version]; index++; view.coreData.shoes ||= [];\n"
        "// coreData.runningGoal.version++ in a comment is fine\n",
        encoding="utf-8")
    assert check_architecture.core_data_violations(tmp_path, ["app-reads.js"]) == []


def test_frontend_coupling_matches_the_recorded_ratchet():
    """SPEC-100: the recorded baseline is exactly today's cross-script coupling."""
    import json

    frontend = check_architecture.ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    baseline = json.loads(check_architecture.RATCHET_BASELINE.read_text(encoding="utf-8"))
    measured = check_architecture.frontend_coupling(frontend, manifest["scripts"])
    assert measured == {key: baseline[key] for key in ("cross_script_names", "mutual_pairs")}
    assert check_architecture.coupling_violations(measured, baseline) == []


def test_coupling_ratchet_rejects_growth_and_unrecorded_improvement(tmp_path):
    """SPEC-100: a new shared name or mutual pair fails, and so does a stale baseline."""
    (tmp_path / "a.js").write_text(
        "function alpha() { return beta(); }\n"
        "// gamma is only mentioned in a comment\n"
        "/* delta too */\n"
        "const hooks = { gamma: 1, delta: () => hooks.gamma };\n"
        "const pick = ok ? hooks : other;\n", encoding="utf-8")
    (tmp_path / "b.js").write_text("let beta = () => alpha([...delta]);\n", encoding="utf-8")
    (tmp_path / "c.js").write_text(
        "function gamma() { const alpha = 1; return alpha; }\nconst delta = [2];\n", encoding="utf-8")
    scripts = ["a.js", "b.js", "c.js"]
    assert check_architecture.frontend_script_dependencies(tmp_path, scripts) == {
        ("a.js", "b.js"): {"beta"}, ("b.js", "a.js"): {"alpha"}, ("b.js", "c.js"): {"delta"}}
    measured = check_architecture.frontend_coupling(tmp_path, scripts)
    assert measured == {"cross_script_names": 3, "mutual_pairs": [["a.js", "b.js"]]}

    assert check_architecture.coupling_violations(measured, measured) == []
    grown = check_architecture.coupling_violations(measured, {"cross_script_names": 1, "mutual_pairs": []})
    assert len(grown) == 2 and "budget is 1" in grown[0] and "a.js and b.js now use each other" in grown[1]
    stale = check_architecture.coupling_violations(
        measured, {"cross_script_names": 4, "mutual_pairs": [["a.js", "b.js"], ["b.js", "c.js"]]})
    assert len(stale) == 2 and "from 4 to 3" in stale[0] and "remove the pair" in stale[1]


def test_backend_complexity_is_linted_and_exemptions_only_shrink(tmp_path):
    """SPEC-100: ruff enforces C901 on backend code; `# noqa: C901` lines are budgeted.

    SPEC-154 lowered the limit from 10 to 9; like the ratchet, it only goes down.
    """
    import json
    import tomllib

    lint = tomllib.loads((check_architecture.ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["ruff"]["lint"]
    assert "C901" in lint["select"] and lint["mccabe"]["max-complexity"] == 9
    # SPEC-110: no folder is exempt any more (scripts/ and unit_tests/ included).
    assert not any("C901" in rules for rules in lint.get("per-file-ignores", {}).values())

    baseline = json.loads(check_architecture.RATCHET_BASELINE.read_text(encoding="utf-8"))
    exemptions = check_architecture.complexity_exemptions()
    assert len(exemptions) == baseline["complexity_exemptions"]

    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "big.py").write_text(
        "def big():  # noqa: C901\n    pass\n\n\ndef other():  # noqa: E501, C901\n    pass\n"
        "# C901 mentioned without noqa\n", encoding="utf-8")
    assert check_architecture.complexity_exemptions(backend) == ["backend/big.py:1", "backend/big.py:5"]
    assert check_architecture.complexity_exemption_violations(["x", "y"], 2) == []
    assert "split the new one" in check_architecture.complexity_exemption_violations(["x", "y"], 1)[0]
    assert "from 3 to 2" in check_architecture.complexity_exemption_violations(["x", "y"], 3)[0]


def test_complexity_exemptions_cover_scripts_unit_tests_and_broad_noqa(tmp_path, monkeypatch):
    """TENG-40: scripts/ and unit_tests/, bare noqa, and file-level ruff/flake8 noqa are all caught."""
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    for folder in ("backend", "scripts", "unit_tests"):
        (tmp_path / folder).mkdir()
    (tmp_path / "backend" / "ok.py").write_text(
        '"""# noqa: C901 in a docstring is not a comment."""\n'
        'LITERAL = "# ruff: noqa"\n'
        "def ok():  # noqa: BLE001 - specific non-C901 rule\n"
        "    return LITERAL  # noqa-style prose is not a directive\n"
        "# ruff: noqa: BLE001\n"
        "# flake8: noqa: BLE001\n",
        encoding="utf-8",
    )
    (tmp_path / "scripts" / "tool.py").write_text(
        "def explicit():  # noqa: C901\n    pass\n"
        "def bare():  # noqa\n    pass\n"
        "def bare_note():  # noqa - silence all\n    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "unit_tests" / "test_sample.py").write_text(
        "# ruff: noqa\n"
        "# ruff: noqa: E501, C901\n"
        "# flake8: noqa\n"
        "# flake8: noqa: C901\n"
        "def f():  # note # NOQA\n    pass\n",
        encoding="utf-8",
    )
    assert check_architecture.complexity_exemptions() == [
        "scripts/tool.py:1",
        "scripts/tool.py:3",
        "scripts/tool.py:5",
        "unit_tests/test_sample.py:1",
        "unit_tests/test_sample.py:2",
        "unit_tests/test_sample.py:3",
        "unit_tests/test_sample.py:4",
        "unit_tests/test_sample.py:5",
    ]
    violations = check_architecture.complexity_exemption_violations(
        check_architecture.complexity_exemptions(), 0
    )
    assert len(violations) == 1 and "scripts/tool.py:1" in violations[0] and "unit_tests/test_sample.py:2" in violations[0]


def test_complexity_exemptions_cover_ruff_suppression_comments(tmp_path):
    """TENG-76: ruff's disable/ignore/file-ignore comments silence C901 just like noqa."""
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "big.py").write_text(
        "# ruff: file-ignore[C901]\n"
        "# ruff: disable[E501, C901] generated table\n"
        "def big():\n    pass\n"
        "# ruff: enable[E501, C901]\n"
        "def other():  # ruff:ignore[ C901 ]\n    pass\n"
        "def third():  # note # ruff: ignore[C901, E501]\n    pass\n",
        encoding="utf-8")
    (backend / "ok.py").write_text(
        "# ruff: file-ignore[E501]\n"
        "# ruff: disable[BLE001] not about C901\n"
        "def ok():  # ruff: ignore[E501, BLE001]\n    pass\n"
        "# ruff: enable[C901]\n"
        "# the ruff ignore[C901] comment in prose\n"
        'LITERAL = "# ruff: ignore[C901]"\n',
        encoding="utf-8")
    assert check_architecture.complexity_exemptions(backend) == [
        "backend/big.py:1", "backend/big.py:2", "backend/big.py:6", "backend/big.py:8"]


def test_scripts_call_only_earlier_scripts_while_loading(tmp_path):
    """SPEC-106: a top-level call to a function of a later script fails in the browser."""
    import json

    frontend = check_architecture.ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    assert check_architecture.load_order_violations(frontend, manifest["scripts"]) == []

    (tmp_path / "early.js").write_text(
        "function hook() {}\nregisterLater({ a: 1 });\nhook();\nfunction run() { registerLater(); }\n", encoding="utf-8")
    (tmp_path / "late.js").write_text("function registerLater() {}\nhook();\n", encoding="utf-8")
    assert check_architecture.load_order_violations(tmp_path, ["early.js", "late.js"]) == [
        "early.js calls registerLater() while loading, but late.js loads later"]
    # SPEC-177: a frozen namespace of a later script does not exist yet either.
    (tmp_path / "early.js").write_text(
        "appLate.start();\nvoid appLate.menu.open(1);\nearly.go();\nfunction run() { appLate.start(); }\n"
        "const early = 1;\n", encoding="utf-8")
    (tmp_path / "late.js").write_text("const appLate = Object.freeze({ start });\nearly.go();\n", encoding="utf-8")
    assert check_architecture.load_order_violations(tmp_path, ["early.js", "late.js"]) == [
        "early.js calls appLate.start() while loading, but late.js loads later",
        "early.js calls appLate.menu.open() while loading, but late.js loads later"]


def test_only_the_session_module_writes_the_signed_in_identity(tmp_path):
    """SPEC-109: startAuthSession/endAuthSession in app-session.js are the only writers."""
    import json

    frontend = check_architecture.ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    assert check_architecture.session_write_violations(frontend, manifest["scripts"]) == []

    (tmp_path / "app-session.js").write_text("let authToken = null;\nfunction start(t) { authToken = t; }\n", encoding="utf-8")
    (tmp_path / "app-auth.js").write_text(
        "function signIn(t) { authToken = t; }\nauthGeneration += 1;\nif (authToken === null) go();\n"
        "// authToken = 'comment'\nconst view = { currentUser: 1 };\n", encoding="utf-8")
    (tmp_path / "app-local.js").write_text("function f() { let currentUser = 1; currentUser = 2; }\n", encoding="utf-8")
    assert check_architecture.session_write_violations(tmp_path, ["app-session.js", "app-auth.js", "app-local.js"]) == [
        "app-auth.js:1: function signIn(t) { authToken = t; }", "app-auth.js:2: authGeneration += 1;"]


def test_every_write_operator_on_the_session_identity_is_rejected(tmp_path):
    """TENG-76: `authToken ||= null` names the SPEC-109 rule instead of only moving the coupling count."""
    writes = [
        *(f"authToken {operator} value;" for operator in _ASSIGNMENT_OPERATORS),
        "authGeneration++;",
        "authGeneration --;",
        "++authGeneration;",
        "if (ready) --authGeneration;",
    ]
    (tmp_path / "app-writes.js").write_text("\n".join(writes) + "\n", encoding="utf-8")
    assert check_architecture.session_write_violations(tmp_path, ["app-writes.js"]) == [
        f"app-writes.js:{number}: {line}" for number, line in enumerate(writes, 1)]

    (tmp_path / "app-reads.js").write_text(
        "if (authToken === null || authToken == null || authToken !== other) go();\n"
        "if (authGeneration <= 2 || authGeneration >= 1) go(authToken => authToken);\n"
        "const token = authToken || null; const name = currentUser ?? '';\n"
        "session.authToken ||= null; ++session.authGeneration;\n",
        encoding="utf-8")
    (tmp_path / "app-local.js").write_text(
        "function f() { let currentUser; currentUser ??= 1; ++currentUser; }\n", encoding="utf-8")
    assert check_architecture.session_write_violations(tmp_path, ["app-reads.js", "app-local.js"]) == []


def test_frontend_functions_stay_short_or_only_shrink(tmp_path):
    """SPEC-111: a new function over 80 lines fails; a recorded long one may only shrink."""
    import json

    frontend = check_architecture.ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    baseline = json.loads(check_architecture.RATCHET_BASELINE.read_text(encoding="utf-8"))
    lengths = check_architecture.frontend_function_lengths(frontend, manifest["scripts"] + manifest["modules"])
    assert check_architecture.function_length_violations(lengths, baseline["long_functions"]) == []
    assert lengths["app-agent.js:sendAgentMessage"] <= check_architecture.FUNCTION_LINE_LIMIT
    assert lengths["app-shoe-charts.js:renderCharts"] <= check_architecture.FUNCTION_LINE_LIMIT

    body = "\n".join("  step();" for _ in range(85))
    (tmp_path / "a.js").write_text(f"function long() {{\n{body}\n}}\n\nasync function short() {{\n  return 1;\n}}\n",
                                   encoding="utf-8")
    (tmp_path / "m.mjs").write_text("export function made() {\n  return {\n    a: 1,\n  };\n}\n", encoding="utf-8")
    lengths = check_architecture.frontend_function_lengths(tmp_path, ["a.js", "m.mjs"])
    assert lengths == {"a.js:long": 87, "a.js:short": 3, "m.mjs:made": 5}
    violations = check_architecture.function_length_violations
    assert "split it into named steps" in violations(lengths, {})[0]
    assert violations(lengths, {"a.js:long": 87}) == []
    assert "grew from 80 to 87" in violations(lengths, {"a.js:long": 80})[0]
    assert "set it to 87" in violations(lengths, {"a.js:long": 90})[0]
    assert "remove it from" in violations({"a.js:long": 70}, {"a.js:long": 87})[0]
    assert "no longer exists" in violations({}, {"a.js:gone": 99})[0]


def test_single_line_frontend_functions_do_not_swallow_following_functions(tmp_path):
    """TENG-40: single-line top-level functions close on their declaration line and never swallow neighbors."""
    import json

    frontend = check_architecture.ROOT / "frontend"
    manifest = json.loads((frontend / "assets.json").read_text(encoding="utf-8"))
    real_lengths = check_architecture.frontend_function_lengths(
        frontend, manifest["scripts"] + manifest["modules"]
    )
    for single in (
        "app-auth.js:translateError",
        "app-auth.js:showAuthError",
        "app-auth.js:hideAuthError",
        "app-auth.js:handleLogout",
        "app-dashboard.js:fmtPct",
        "app-dashboard.js:fmtCostPerKm",
        "app-format.js:fmtDate",
        "app-format.js:floorShoeKm",
        "app-format.js:formatShoeMileage",
        "app-runs.js:allRunShoes",
        "app-runs.js:runShoe",
        "app-shoes.js:openAddModal",
        "app-shoes.js:closeModal",
    ):
        assert real_lengths[single] == 1, single
    for following in (
        "app-auth.js:handleLogin",
        "app-dashboard.js:renderCards",
        "app-format.js:forecastSourceText",
        "app-format.js:progressColor",
        "app-runs.js:prePurchaseWarning",
    ):
        assert 1 < real_lengths[following] <= check_architecture.FUNCTION_LINE_LIMIT, following

    long_body = "\n".join("  step();" for _ in range(81))
    (tmp_path / "mix.js").write_text(
        "function oneLine(x = {}) { return { v: '{' + x }; } // trailing {\n"
        "function secondLine(d) { return `${d}`; };\n"
        "const MAP = {\n"
        "  a: 1,\n"
        "};\n"
        f"async function tooLong(opts = {{}}) {{\n{long_body}\n}}\n"
        "function multiParam(a = {}\n"
        ") {\n"
        "  return a;\n"
        "}\n"
        "function multiTemplate() { return `prefix }\n"
        "  body`;\n"
        "}\n",
        encoding="utf-8",
    )
    measured = check_architecture.frontend_function_lengths(tmp_path, ["mix.js"])
    assert measured == {
        "mix.js:oneLine": 1,
        "mix.js:secondLine": 1,
        "mix.js:tooLong": 83,
        "mix.js:multiParam": 4,
        "mix.js:multiTemplate": 3,
    }
    violations = check_architecture.function_length_violations(measured, {})
    assert len(violations) == 1 and "mix.js:tooLong has 83 lines" in violations[0]


def test_long_class_methods_and_arrow_functions_count_too(tmp_path):
    """SPEC-177: a method or a top-level arrow function has the same limit as a function."""
    body = "\n".join("    step();" for _ in range(81))
    (tmp_path / "kinds.js").write_text(
        "class Panel {\n  constructor(a) {\n    this.a = a;\n  }\n"
        f"  async load(id, options = {{}}) {{\n{body}\n  }}\n"
        "  render() { return `${this.a}`; }\n"
        "  static of(a) {\n    if (a) {\n      return a;\n    }\n    return null;\n  }\n}\n"
        f"const draw = async (a, b) => {{\n{body}\n}};\n"
        "const double = value => value * 2;\n"
        "const once = value => {\n  return value;\n};\n"
        "function last() {\n  return 1;\n}\n", encoding="utf-8")
    measured = check_architecture.frontend_function_lengths(tmp_path, ["kinds.js"])
    assert measured == {
        "kinds.js:Panel.constructor": 3, "kinds.js:Panel.load": 83, "kinds.js:Panel.of": 6,
        "kinds.js:draw": 83, "kinds.js:once": 3, "kinds.js:last": 3,
    }
    assert [problem.split(" has ")[0] for problem in check_architecture.function_length_violations(measured, {})] == [
        "kinds.js:Panel.load", "kinds.js:draw"]


def test_read_models_never_depend_on_application_services():
    """SPEC-139: dependency runs services -> read models, never back."""
    for path in sorted((check_architecture.ROOT / "backend" / "read_models").glob("*.py")):
        assert check_architecture.forbidden_dependency_chain(path, ("backend.services",)) is None, path


def test_root_rules_never_import_read_models(tmp_path, monkeypatch):
    """SPEC-184 AC-6: read models build on the backend root modules, never the other way round."""
    backend = check_architecture.ROOT / "backend"
    assert check_architecture.root_read_model_imports(backend) == []
    assert all((backend / name).is_file() for name in check_architecture.READ_MODEL_ADAPTERS)
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    (tmp_path / "backend" / "read_models").mkdir(parents=True)
    (tmp_path / "backend" / "read_models" / "shoes.py").write_text("", encoding="utf-8")
    (tmp_path / "backend" / "metrics.py").write_text("from backend.read_models import shoes\n", encoding="utf-8")
    (tmp_path / "backend" / "report_llm.py").write_text("import backend.read_models.shoes\n", encoding="utf-8")
    assert check_architecture.root_read_model_imports(tmp_path / "backend") == [
        "backend/metrics.py imports backend.read_models", "backend/metrics.py imports backend.read_models.shoes"]


def test_tool_adapters_never_build_queries(tmp_path, monkeypatch):
    """SPEC-139: agent tools read through read models; a query in a tool is reported."""
    assert check_architecture.tool_query_violations(check_architecture.ROOT / "backend" / "tools") == []
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    tools = tmp_path / "backend" / "tools"
    tools.mkdir(parents=True)
    (tools / "adapter.py").write_text("def names(db):\n    return db.query(1).all()\n", encoding="utf-8")
    assert check_architecture.tool_query_violations(tools) == ["backend/tools/adapter.py:2"]


def test_private_helpers_stay_in_their_module(tmp_path, monkeypatch):
    """SPEC-140: importing or calling another module's underscore name is reported."""
    assert check_architecture.private_import_violations(check_architecture.ROOT / "backend") == []
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "parser.py").write_text("def _key(value):\n    return value\n", encoding="utf-8")
    (backend / "importer.py").write_text("from backend.parser import _key\n", encoding="utf-8")
    (backend / "caller.py").write_text(
        "from backend import parser\n\ndef run(value):\n    return parser._key(value), parser.__name__\n",
        encoding="utf-8")
    assert check_architecture.private_import_violations(backend) == [
        "backend/caller.py:4 uses parser._key", "backend/importer.py:1 imports _key"]


def test_private_helpers_are_checked_across_subpackages_aliases_and_full_paths(tmp_path, monkeypatch):
    """SPEC-140: sub-package, relative, aliased and dotted-path calls of another module's underscore name."""
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    backend = tmp_path / "backend"
    services = backend / "services"
    services.mkdir(parents=True)
    (services / "accounts.py").write_text("def _secret():\n    return 1\n", encoding="utf-8")
    (backend / "auth.py").write_text("def _secret():\n    return 2\n", encoding="utf-8")
    (services / "sibling.py").write_text(
        "from . import accounts\nfrom .accounts import _secret\n\ndef g():\n    return accounts._secret()\n",
        encoding="utf-8")
    (backend / "caller.py").write_text(
        "from backend.services import accounts\nfrom backend import auth as auth_mod\nimport backend.auth\n"
        "import backend.services.accounts as acc\n\n"
        "def f():\n    return accounts._secret(), auth_mod._secret(), backend.auth._secret(), acc._secret()\n",
        encoding="utf-8")
    assert check_architecture.private_import_violations(backend) == [
        "backend/caller.py:7 uses accounts._secret",
        "backend/caller.py:7 uses auth_mod._secret",
        "backend/caller.py:7 uses backend.auth._secret",
        "backend/caller.py:7 uses acc._secret",
        "backend/services/sibling.py:2 imports _secret",
        "backend/services/sibling.py:5 uses accounts._secret",
    ]


def test_private_attributes_of_imported_objects_are_not_module_calls(tmp_path, monkeypatch):
    """SPEC-140: ``from backend.x import bar`` binds an object, even when a ``backend/bar.py`` exists."""
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    backend = tmp_path / "backend"
    services = backend / "services"
    services.mkdir(parents=True)
    (backend / "bar.py").write_text("def _hidden():\n    return 0\n", encoding="utf-8")
    (services / "foo.py").write_text("class bar:\n    _slot = 1\n", encoding="utf-8")
    (backend / "user.py").write_text(
        "from backend.services.foo import bar\n\ndef f(self):\n    return bar._slot, self._own\n",
        encoding="utf-8")
    assert check_architecture.private_import_violations(backend) == []


def test_backend_modules_have_no_import_cycle_even_for_type_checking():
    """SPEC-142/SPEC-175: no backend import cycle of any length, including relative/TYPE_CHECKING imports."""
    backend = check_architecture.ROOT / "backend"
    paths = {
        ".".join(path.relative_to(check_architecture.ROOT).with_suffix("").parts): path
        for path in backend.rglob("*.py")
    }
    edges = {
        module: {target for target in check_architecture.project_dependencies(path) if target in paths and target != module}
        for module, path in paths.items()
    }
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[str] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for target in sorted(edges.get(node, ())):
            if state.get(target) == 1:
                start = stack.index(target)
                cycles.append(" -> ".join([*stack[start:], target]))
            elif state.get(target, 0) == 0:
                visit(target)
        stack.pop()
        state[node] = 2

    for module in sorted(edges):
        if state.get(module, 0) == 0:
            visit(module)
    assert cycles == []


def test_pure_race_rules_and_import_patches_need_no_service():
    """SPEC-163: the same-day goal rule is a pure module, so the import patches depend on no service."""
    assert check_architecture.pure_module_violations() == []


def test_pure_rules_are_checked_transitively_and_patches_by_their_own_imports(tmp_path, monkeypatch):
    """SPEC-164: a helper reaching a service breaks a pure rule; a relative service import breaks the patches.
    Since v5.8.9 the archive contract reads its caps outside services, so the patches are pure all the way down too."""
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    services = tmp_path / "backend" / "services"
    services.mkdir(parents=True)
    (tmp_path / "backend" / "helper.py").write_text("from backend.services import retention\n", encoding="utf-8")
    (tmp_path / "backend" / "race_result_rules.py").write_text("from backend import helper\n", encoding="utf-8")
    (services / "account_import_changes.py").write_text(
        "from .race_results import goal_edit_patch\n", encoding="utf-8")
    assert check_architecture.pure_module_violations() == [
        "backend/race_result_rules.py -> backend.helper -> backend.services",
        "backend/services/account_import_changes.py -> backend.services.race_results",
        "backend/services/account_import_changes.py imports backend.services.race_results",
    ]
    (services / "account_import_changes.py").write_text("from backend import helper\n", encoding="utf-8")
    assert "backend/services/account_import_changes.py -> backend.helper -> backend.services" in (
        check_architecture.pure_module_violations())


def test_a_renamed_pure_module_is_named_instead_of_crashing(tmp_path, monkeypatch):
    """SPEC-164: a module on the purity list that no longer exists says so; the check does not crash."""
    monkeypatch.setattr(check_architecture, "ROOT", tmp_path)
    services = tmp_path / "backend" / "services"
    services.mkdir(parents=True)
    (services / "account_import_changes.py").write_text("from backend import models\n", encoding="utf-8")
    assert check_architecture.pure_module_violations() == [
        "backend/race_result_rules.py no longer exists; update PURE_RULE_MODULES/QUERY_FREE_MODULES",
    ]
