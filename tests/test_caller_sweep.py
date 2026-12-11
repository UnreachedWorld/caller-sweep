# Copyright (c) 2026 Unreached. Licensed under the terms in LICENSE.
"""Proves Caller Sweep names a caller that omits a default another change set changed.

Explicit arguments stay quiet. A call that cannot be resolved is unknown, never absent.
The check is read-only. It reads git objects only.
"""

import subprocess
from pathlib import Path


HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "caller_sweep.py"
FIXTURES = HERE / "fixtures"


def _run(argv, cwd):
    """Run one command and keep its text."""
    done = subprocess.run(argv, cwd=cwd, text=True, capture_output=True, check=False)
    return done.returncode, done.stdout, done.stderr


def _git(repo, *args):
    """Run git inside a corpus repo."""
    code, out, err = _run(["git", *args], repo)
    if code != 0:
        raise AssertionError(err or out)
    return out


def _write(path, text):
    """Write one corpus file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _repo(tmp, base_files):
    """Start a corpus repo at one base commit."""
    repo = Path(tmp) / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "corpus@example.com")
    _git(repo, "config", "user.name", "corpus")
    for path, text in base_files:
        _write(repo / path, text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD").strip()
    return repo, base


def _branch(repo, base, name, files):
    """Commit one slice on the base and return its hash."""
    _git(repo, "checkout", "-q", "-B", name, base)
    for path, text in files:
        _write(repo / path, text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD").strip()


def _sweep(root, base, slices):
    """Run Caller Sweep and return the code and the output."""
    argv = ["python3", str(TOOL), "--base", base, "--root", str(root)]
    for name, sha in slices:
        argv.append("--slice")
        argv.append(name + "=" + sha)
    return _run(argv, root)


def _rows(out):
    """Caller rows, leaving out the summary and the file list."""
    rows = []
    for line in out.splitlines():
        if " -> " not in line:
            continue
        if line.strip():
            rows.append(line)
    return rows


def _tree(folder):
    """Corpus files for one commit, with the .txt suffix taken off."""
    files = []
    for path in sorted(folder.rglob("*.txt")):
        rel = path.relative_to(folder).as_posix()[:-4]
        files.append((rel, path.read_text(encoding="utf-8")))
    return files


def _case(tmp, name):
    """Build one synthetic base, slice A and slice B."""
    folder = FIXTURES / "cases" / name
    repo, base = _repo(tmp, _tree(folder / "base"))
    slice_a = _branch(repo, base, "slice-a", _tree(folder / "slice_a"))
    slice_b = _branch(repo, base, "slice-b", _tree(folder / "slice_b"))
    return repo, base, slice_a, slice_b


def _hold(name):
    """Read one hold-corpus file."""
    return (FIXTURES / "hold" / name).read_text(encoding="utf-8")


def _hold_repo(tmp, helper, test_name, test_text):
    """Build a base, a helper slice, and a caller slice."""
    repo, base = _repo(tmp, [("tools/helper.py", _hold("base-helper.py.txt"))])
    slice_a = _branch(repo, base, "slice-a", [("tools/helper.py", _hold(helper))])
    slice_b = _branch(repo, base, "slice-b", [(test_name, test_text)])
    return repo, base, slice_a, slice_b


def _line_of(text, snippet):
    """The 1-based line that contains one snippet."""
    for number, line in enumerate(text.splitlines(), 1):
        if snippet in line:
            return number
    raise AssertionError(snippet)


def test_explicit_argument_is_quiet(tmp_path):
    """Prints no row when the corpus passes the seal by name or by position."""
    repo, base, slice_a, slice_b = _case(tmp_path, "a2")
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    assert _rows(out) == []
    assert "OMITTED" not in out
    assert "UNKNOWN" not in out


def test_unresolved_calls_are_unknown(tmp_path):
    """Prints unknown for an alias, a factory, getattr, partial and import_module."""
    repo, base, slice_a, slice_b = _case(tmp_path, "a3")
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    caller = "core/tests/test_unresolved_callers.py"
    change = "configure seal: (none) -> MARK"
    wanted = [
        f"A {change} {caller}:20 UNKNOWN",
        f"A {change} {caller}:25 UNKNOWN",
        f"A {change} {caller}:30 UNKNOWN",
        f"A {change} {caller}:35 UNKNOWN",
        f"A {change} {caller}:40 UNKNOWN",
    ]
    assert _rows(out) == wanted, out


def test_rename_only_prints_nothing(tmp_path):
    """Prints no row when a slice only renames a local."""
    repo, base, slice_a, slice_b = _case(tmp_path, "a4")
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    assert _rows(out) == []
    assert out.splitlines()[0] == "caller-sweep: 0 omitted, 0 unknown, 0 functions, callers: whole tree; helpers: tools, core"


def test_from_tools_import_is_not_silent(tmp_path):
    """Names a from-import and a dotted tools import that omit the new seal."""
    text = _hold("from-tools-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_from_tools.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    change = "configure seal: (none) -> MARK"
    path = "core/tests/test_from_tools.py"
    wanted = [
        f"A {change} {path}:{_line_of(text, 'tf(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'tools.helper.configure(tmp_path)')} OMITTED",
    ]
    assert _rows(out) == wanted, out


def test_saved_attribute_is_unknown(tmp_path):
    """Prints unknown when the helper is saved from an attribute and then called."""
    text = _hold("attr-alias-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_attr_alias.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    number = _line_of(text, "p(tmp_path)")
    rows = _rows(out)
    assert len(rows) == 1, out
    assert rows[0].endswith(f"core/tests/test_attr_alias.py:{number} UNKNOWN"), out
    assert "OMITTED" not in out


def test_partial_by_name_is_unknown(tmp_path):
    """Prints unknown for partial imported by name."""
    text = _hold("partial-name-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_partial_name.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    number = _line_of(text, "partial(configure)(tmp_path)")
    rows = _rows(out)
    assert len(rows) == 1, out
    assert rows[0].endswith(f"core/tests/test_partial_name.py:{number} UNKNOWN"), out


def test_calls_in_decorator_and_default(tmp_path):
    """Names a call written in a decorator and a call written as a default."""
    text = _hold("decorator-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_decorator_call.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    change = "configure seal: (none) -> MARK"
    path = "core/tests/test_decorator_call.py"
    wanted = [
        f"A {change} {path}:{_line_of(text, '@outer(configure(None))')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'def test_default(tmp_path=configure(None))')} OMITTED",
    ]
    assert _rows(out) == wanted, out


def test_branch_call_is_one_row(tmp_path):
    """Prints one row for each call inside a branch, a try, and a with."""
    text = _hold("branch-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_branch_call.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    assert len(rows) == 3, out
    assert len({line.rsplit(":", 1)[0] for line in rows}) == 1
    assert all(line.endswith("OMITTED") for line in rows)


def test_positional_only_seal_is_seen(tmp_path):
    """A positional-only seal is omitted when absent and quiet when passed."""
    text = _hold("posonly-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "posonly-helper.py.txt",
        "core/tests/test_posonly.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    assert len(rows) == 1, out
    assert "seal: (none) -> MARK" in rows[0]
    assert rows[0].endswith(f"core/tests/test_posonly.py:{_line_of(text, 'configure()')} OMITTED")
    assert "legacy.yaml" not in out


def test_renamed_parameter_is_a_change(tmp_path):
    """A parameter rename with no default is reported when the call omits it."""
    text = _hold("rename-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "rename-helper.py.txt",
        "core/tests/test_renamed_param.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    assert len(rows) == 1, out
    assert "folder: scratch -> folder" in rows[0]
    assert rows[0].endswith(f"core/tests/test_renamed_param.py:{_line_of(text, 'configure()')} OMITTED")


def test_unparsed_caller_is_unknown(tmp_path):
    """Prints one unknown row when a caller file does not parse."""
    text = _hold("parse-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_unparsed.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    assert len(rows) == 1, out
    assert rows[0].endswith("core/tests/test_unparsed.py:1 UNKNOWN"), out


def test_loaded_module_call_is_unknown(tmp_path):
    """Prints unknown when the module object is returned and then called."""
    text = _hold("loaded-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_loaded.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    number = _line_of(text, "load().configure(tmp_path)")
    rows = _rows(out)
    assert len(rows) == 1, out
    assert rows[0].endswith(f"core/tests/test_loaded.py:{number} UNKNOWN"), out
    assert "OMITTED" not in out


def test_passed_value_is_unknown(tmp_path):
    """Prints unknown when the helper is a callback, a dict entry, or a list entry."""
    text = _hold("value-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_passed_value.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    change = "configure seal: (none) -> MARK"
    path = "core/tests/test_passed_value.py"
    wanted = [
        f"A {change} {path}:{_line_of(text, 'run(f, 1)')} UNKNOWN",
        f"A {change} {path}:{_line_of(text, 'run(th.configure, 2)')} UNKNOWN",
        f"A {change} {path}:{_line_of(text, '{\"a\": f}')} UNKNOWN",
        f"A {change} {path}:{_line_of(text, '[th.configure]')} UNKNOWN",
    ]
    assert _rows(out) == wanted, out


def test_while_and_factory_alias_are_seen(tmp_path):
    """A call inside a while is kept, and a saved factory result is unknown."""
    text = _hold("while-alias-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_while_alias.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    change = "configure seal: (none) -> MARK"
    path = "core/tests/test_while_alias.py"
    wanted = [
        f"A {change} {path}:{_line_of(text, 'while flag and configure(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, '        configure(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'helper(tmp_path)')} UNKNOWN",
        f"A {change} {path}:{_line_of(text, 'factory()(tmp_path)')} UNKNOWN",
    ]
    assert _rows(out) == wanted, out


def test_header_call_and_alias_chain_are_seen(tmp_path):
    """A call that is the whole header is kept, and an alias of an alias is unknown."""
    text = _hold("header-chain-test.py.txt")
    repo, base, slice_a, slice_b = _hold_repo(
        tmp_path,
        "seal-helper.py.txt",
        "core/tests/test_header_chain.py",
        text,
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    change = "configure seal: (none) -> MARK"
    path = "core/tests/test_header_chain.py"
    wanted = [
        f"A {change} {path}:{_line_of(text, 'if configure(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'while configure(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'for _item in configure(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'with configure(tmp_path)')} OMITTED",
        f"A {change} {path}:{_line_of(text, 'second(tmp_path)')} UNKNOWN",
    ]
    assert _rows(out) == wanted, out


def test_callers_outside_the_test_tree_are_seen(tmp_path):
    """Names a caller under services and a caller under scripts."""
    services = _hold("services-caller.py.txt")
    scripts = _hold("scripts-caller.py.txt")
    repo, base = _repo(tmp_path, [("tools/helper.py", _hold("base-helper.py.txt"))])
    slice_a = _branch(repo, base, "slice-a", [("tools/helper.py", _hold("seal-helper.py.txt"))])
    slice_b = _branch(
        repo,
        base,
        "slice-b",
        [("services/caller.py", services), ("scripts/caller.py", scripts)],
    )
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    change = "configure seal: (none) -> MARK"
    wanted = [
        f"A {change} {path}:{number} OMITTED"
        for path, number in (
            ("scripts/caller.py", _line_of(scripts, "return configure(tmp_path)")),
            ("services/caller.py", _line_of(services, "return configure(tmp_path)")),
        )
    ]
    assert _rows(out) == sorted(wanted), out
    assert "callers: whole tree; helpers: tools, core" in out


def test_renamed_parameter_keeps_the_default_change(tmp_path):
    """A same-length rename records None becoming False."""
    text = _hold("rename-default-test.py.txt")
    repo, base = _repo(tmp_path, [("tools/helper.py", _hold("rename-default-base.py.txt"))])
    slice_a = _branch(repo, base, "slice-a", [("tools/helper.py", _hold("rename-default-helper.py.txt"))])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/test_rename_default.py", text)])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    assert any("chosen: None -> False" in row and row.endswith("OMITTED") for row in rows), out
    assert any("chosen: schedule_id -> chosen" in row for row in rows), out


def test_summary_names_the_function_when_no_caller_is_printed(tmp_path):
    """The summary names a changed function when it prints no caller row."""
    repo, base = _repo(tmp_path, [("tools/helper.py", _hold("base-helper.py.txt"))])
    changed = _hold("base-helper.py.txt").replace(
        "def configure(scratch):",
        "def configure(scratch=None):",
        1,
    )
    slice_a = _branch(repo, base, "slice-a", [("tools/helper.py", changed)])
    slice_b = _branch(repo, base, "slice-b", [("services/note.py", '"""No caller here."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    assert _rows(out) == []
    summary = next(line for line in out.splitlines() if line.startswith("caller-sweep:"))
    assert "tools/helper.py configure" in summary, out
    assert "callers: whole tree; helpers: tools, core" in summary, out


def test_neighbouring_keyword_only_stays_on_its_function(tmp_path):
    """A later base edit that moves a keyword-only parameter onto the next function is not the slice's change."""
    old = (
        "def entry_details(state, ctx, agent, accepts):\n"
        "    return _inner(state, ctx, agent, accepts)\n"
        "\n"
        "def _inner(state, ctx, agent, accepts, *, chosen=False):\n"
        "    return chosen\n"
        "\n"
        "def outer_details(state, ctx, agent, view, reference, accepts, *, chosen=False):\n"
        "    return _inner(state, ctx, agent, accepts, chosen=chosen)\n"
    )
    new = (
        "def entry_details(state, ctx, agent, accepts):\n"
        "    return _inner(state, ctx, agent, accepts)\n"
        "\n"
        "def _inner(state, ctx, agent, accepts, *, schedule_id=None):\n"
        "    return schedule_id\n"
        "\n"
        "def outer_details(state, ctx, agent, view, reference, accepts, *, chosen=False):\n"
        "    schedule = reference if chosen else None\n"
        "    return _inner(state, ctx, agent, accepts, schedule_id=schedule)\n"
    )
    repo, ancestor = _repo(
        tmp_path,
        [("core/paid.py", old)],
    )
    older = _branch(repo, ancestor, "older", [("core/tests/note.py", '"""Unrelated."""\n')])
    base = _branch(
        repo,
        ancestor,
        "later-base",
        [("core/paid.py", new)],
    )
    other = _branch(repo, base, "other", [("core/tests/other.py", '"""Second slice."""\n')])
    code, out, err = _sweep(repo, base, (("older", older), ("other", other)))
    assert code == 0, err
    assert _rows(out) == [], out
    assert "0 omitted, 0 unknown, 0 functions" in out, out


def test_constructor_call_matches_init(tmp_path):
    """K() omits a new default on K.__init__, and K(False) stays quiet."""
    base_text = "class K:\n    def __init__(self, flag=None):\n        self.flag = flag\n"
    changed = base_text.replace("flag=None", "flag=False", 1)
    caller = "from tools.h import K\n\ndef make():\n    bare = K()\n    passed = K(False)\n"
    repo, base = _repo(tmp_path, [("tools/h.py", base_text), ("core/tests/test_k.py", caller)])
    slice_a = _branch(repo, base, "slice-a", [("tools/h.py", changed)])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/note.py", '"""Note."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    bare = _line_of(caller, "bare = K()")
    passed = _line_of(caller, "passed = K(False)")
    assert any(f"test_k.py:{bare} OMITTED" in row and "K.__init__" in row for row in rows), out
    assert not any(f"test_k.py:{passed}" in row for row in rows), out


def test_same_file_method_does_not_take_another_name(tmp_path):
    """A top-level f and a parameter named f are not the changed method C.f."""
    text = (
        "def f(x):\n"
        "    return x\n"
        "\n"
        "class C:\n"
        "    def f(self, x, flag=None):\n"
        "        return flag\n"
        "\n"
        "def run(f):\n"
        "    return f(1)\n"
        "\n"
        "f(1)\n"
    )
    repo, base = _repo(tmp_path, [("tools/h.py", text)])
    slice_a = _branch(repo, base, "slice-a", [("tools/h.py", text.replace("flag=None", "flag=False", 1))])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/note.py", '"""Note."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    assert _rows(out) == [], out


def test_package_reexport_is_the_helper(tmp_path):
    """A name re-exported by a package is the helper, for a bare call and an attribute call."""
    caller = "from core.pkg import f\nimport core.pkg as p\n\ndef use():\n    f(1)\n    p.f(2)\n"
    repo, base = _repo(
        tmp_path,
        [
            ("tools/h.py", "def f(x):\n    return x\n"),
            ("core/pkg/__init__.py", "from tools.h import f\n"),
            ("core/tests/test_reexport.py", caller),
        ],
    )
    slice_a = _branch(repo, base, "slice-a", [("tools/h.py", "def f(x, flag=False):\n    return flag\n")])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/note.py", '"""Note."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    bare = _line_of(caller, "f(1)")
    attr = _line_of(caller, "p.f(2)")
    assert any(f"test_reexport.py:{bare} OMITTED" in row for row in rows), out
    assert any(f"test_reexport.py:{attr} OMITTED" in row for row in rows), out


def test_summary_names_where_helpers_are_read(tmp_path):
    """A helper outside tools and core is not counted, and the summary says both scopes."""
    repo, base = _repo(tmp_path, [("services/s/h.py", "def f(x):\n    return x\n")])
    slice_a = _branch(repo, base, "slice-a", [("services/s/h.py", "def f(x, flag=False):\n    return x\n")])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/note.py", '"""Note."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    assert _rows(out) == [], out
    summary = next(line for line in out.splitlines() if line.startswith("caller-sweep:"))
    assert summary == "caller-sweep: 0 omitted, 0 unknown, 0 functions, callers: whole tree; helpers: tools, core", out


def test_non_utf8_caller_is_unknown(tmp_path):
    """A caller file that is not UTF-8 is one unknown row."""
    repo, base = _repo(tmp_path, [("tools/h.py", "def helper(flag=None):\n    return flag\n")])
    slice_a = _branch(repo, base, "slice-a", [("tools/h.py", "def helper(flag=False):\n    return flag\n")])
    _git(repo, "checkout", "-q", "-B", "slice-b", base)
    (repo / "core" / "tests").mkdir(parents=True)
    (repo / "core" / "tests" / "bad.py").write_bytes(b"def use():\n    helper(\xff)\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "slice-b")
    slice_b = _git(repo, "rev-parse", "HEAD").strip()
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    assert any(row.endswith("UNKNOWN") and "bad.py:1" in row for row in _rows(out)), out
    assert "Traceback" not in err


def test_required_and_removed_parameters_are_breaks(tmp_path):
    """A new required parameter, a removed parameter, and a longer rename are signature breaks."""
    base_text = (
        "def f(a):\n"
        "    return a\n"
        "\n"
        "def g(a, flag=True):\n"
        "    return flag\n"
        "\n"
        "def h(old=None):\n"
        "    return old\n"
    )
    changed = (
        "def f(a, seal):\n"
        "    return a\n"
        "\n"
        "def g(a):\n"
        "    return a\n"
        "\n"
        "def h(new=None, extra=1):\n"
        "    return new\n"
    )
    caller = (
        "from tools.h import f, g, h\n"
        "\n"
        "def use():\n"
        "    bare = f(1)\n"
        "    passed = f(1, 'seal')\n"
        "    still = g(1, flag=True)\n"
        "    dropped = g(1)\n"
        "    renamed = h(1, old=2)\n"
    )
    repo, base = _repo(tmp_path, [("tools/h.py", base_text), ("core/tests/test_break.py", caller)])
    slice_a = _branch(repo, base, "slice-a", [("tools/h.py", changed)])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/note.py", '"""Note."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    omitted = _line_of(caller, "bare = f(1)")
    passed = _line_of(caller, "passed = f(1, 'seal')")
    removed = _line_of(caller, "still = g(1, flag=True)")
    quiet = _line_of(caller, "dropped = g(1)")
    renamed = _line_of(caller, "renamed = h(1, old=2)")
    assert any(f"test_break.py:{omitted} OMITTED" in row and "seal: (none) -> (required)" in row for row in rows), out
    assert not any(f"test_break.py:{passed}" in row for row in rows), out
    assert any(f"test_break.py:{removed} OMITTED" in row and "flag: True -> old removed" in row for row in rows), out
    assert not any(f"test_break.py:{quiet}" in row for row in rows), out
    assert any(f"test_break.py:{renamed} OMITTED" in row and "old: None -> old removed" in row for row in rows), out


def test_star_does_not_fill_a_keyword_only_parameter(tmp_path):
    """f(1) omits flag when flag is keyword-only after *items."""
    base_text = "def f(*items, flag=None):\n    return flag\n"
    changed = "def f(*items, flag=False):\n    return flag\n"
    caller = "from tools.h import f\n\ndef use():\n    bare = f(1)\n    passed = f(1, flag=False)\n"
    repo, base = _repo(tmp_path, [("tools/h.py", base_text), ("core/tests/test_star.py", caller)])
    slice_a = _branch(repo, base, "slice-a", [("tools/h.py", changed)])
    slice_b = _branch(repo, base, "slice-b", [("core/tests/note.py", '"""Note."""\n')])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    bare = _line_of(caller, "bare = f(1)")
    passed = _line_of(caller, "passed = f(1, flag=False)")
    assert any(
        f"test_star.py:{bare} OMITTED" in row and "flag: None -> False" in row for row in rows
    ), out
    assert not any(f"test_star.py:{passed}" in row for row in rows), out


def test_other_slice_call_in_the_same_file_is_read(tmp_path):
    """A call added by the other slice is read when both slices edit that file."""
    base_caller = "from tools.h import f\n\ndef use():\n    return f(0)\n"
    changed_caller = "from tools.h import f\n\ndef use():\n    first = f(1)\n"
    other_caller = "from tools.h import f\n\ndef use():\n    first = f(1)\n\ndef other():\n    second = f(2)\n"
    repo, base = _repo(
        tmp_path,
        [("tools/h.py", "def f(x):\n    return x\n"), ("core/tests/test_both.py", base_caller)],
    )
    slice_a = _branch(
        repo,
        base,
        "slice-a",
        [
            ("tools/h.py", "def f(x, flag=False):\n    return x\n"),
            ("core/tests/test_both.py", changed_caller),
        ],
    )
    slice_b = _branch(repo, base, "slice-b", [("core/tests/test_both.py", other_caller)])
    code, out, err = _sweep(repo, base, (("A", slice_a), ("B", slice_b)))
    assert code == 0, err
    rows = _rows(out)
    first = _line_of(changed_caller, "first = f(1)")
    second = _line_of(other_caller, "second = f(2)")
    assert any(f"test_both.py:{first} OMITTED" in row for row in rows), out
    assert any(f"test_both.py:{second} OMITTED" in row for row in rows), out


def test_note_only_slice_does_not_keep_the_old_call(tmp_path):
    """A slice that only added a note since the split does not supply the old call."""
    caller_old = "from tools.h import f\n\n\n\n\nf(0)\n"
    caller_new = "from tools.h import f\n\n\n\n\nf(1, flag=False)\n"
    repo, ancestor = _repo(
        tmp_path,
        [("tools/h.py", "def f(x):\n    return x\n"), ("core/tests/c.py", caller_old)],
    )
    other = _branch(repo, ancestor, "other", [("core/tests/note.py", '"""Note."""\n')])
    base = _branch(repo, ancestor, "later-base", [("core/tests/c.py", caller_new)])
    later = _branch(repo, base, "later", [("tools/h.py", "def f(x, flag=False):\n    return x\n")])
    code, out, err = _sweep(repo, base, (("later", later), ("other", other)))
    assert code == 0, err
    assert _rows(out) == [], out
    assert "core/tests/c.py:6" not in out


def test_relative_import_uses_the_package_not_tools(tmp_path):
    """A relative import resolves in its package, not an unrelated tools file."""
    caller = "from .util import f\n\n\n\n\nf(0)\n"
    repo, base = _repo(
        tmp_path,
        [
            ("tools/util.py", "def f(x):\n    return x\n"),
            ("core/pkg/util.py", "def f(x):\n    return x\n"),
            ("core/pkg/c.py", caller),
        ],
    )
    other = _branch(repo, base, "other", [("core/tests/note.py", '"""Note."""\n')])
    later = _branch(
        repo,
        base,
        "later",
        [("core/pkg/util.py", "def f(x, flag=False):\n    return x\n")],
    )
    code, out, err = _sweep(repo, base, (("later", later), ("other", other)))
    assert code == 0, err
    line = _line_of(caller, "f(0)")
    rows = _rows(out)
    assert len(rows) == 1, out
    assert f"core/pkg/c.py:{line} OMITTED" in rows[0], out
    assert "UNKNOWN" not in out


def test_variable_named_like_a_module_is_unknown(tmp_path):
    """A variable that shares a module name is unknown, not silent."""
    caller = "class Store:\n    def f(self, x):\n        return x\n\nstore = Store()\nstore.f(1)\n"
    real = "import tools.h as th\n\nth.f(1)\n"
    repo, base = _repo(
        tmp_path,
        [
            ("tools/h.py", "def f(x):\n    return x\n"),
            ("tools/store.py", "def g(x):\n    return x\n"),
            ("core/tests/c.py", caller),
            ("core/tests/real.py", real),
        ],
    )
    other = _branch(repo, base, "other", [("core/tests/note.py", '"""Note."""\n')])
    later = _branch(repo, base, "later", [("tools/h.py", "def f(x, flag=False):\n    return x\n")])
    code, out, err = _sweep(repo, base, (("later", later), ("other", other)))
    assert code == 0, err
    rows = _rows(out)
    variable = _line_of(caller, "store.f(1)")
    module = _line_of(real, "th.f(1)")
    assert any(f"core/tests/c.py:{variable} UNKNOWN" in row for row in rows), out
    assert any(f"core/tests/real.py:{module} OMITTED" in row for row in rows), out
    assert f"core/tests/c.py:{variable} OMITTED" not in out


def test_binary_caller_is_counted_not_crashed(tmp_path):
    """A caller with a null byte is skipped and counted, and the run does not crash."""
    repo, base = _repo(tmp_path, [("tools/h.py", "def f(x):\n    return x\n")])
    later = _branch(repo, base, "later", [("tools/h.py", "def f(x, flag=False):\n    return x\n")])
    _git(repo, "checkout", "-q", "-B", "other", base)
    (repo / "core" / "tests").mkdir(parents=True)
    (repo / "core" / "tests" / "bin.py").write_bytes(b"from tools.h import f\n\nf(0)\n\x00\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "other")
    other = _git(repo, "rev-parse", "HEAD").strip()
    code, out, err = _sweep(repo, base, (("later", later), ("other", other)))
    assert code == 0, err
    assert "Traceback" not in err
    assert "bin.py" not in out
    assert "binary: 1" in out


def test_attribute_and_annotation_aliases_are_unknown(tmp_path):
    """An alias saved on an attribute or by an annotation is unknown."""
    caller = (
        "from tools.h import f\n"
        "\n"
        "class C:\n"
        "    hook = f\n"
        "\n"
        "    def use(self):\n"
        "        self.hook()\n"
        "        self.cb = f\n"
        "        self.cb(1)\n"
        "\n"
        "g: Callable = f\n"
        "g(1)\n"
    )
    repo, base = _repo(
        tmp_path,
        [("tools/h.py", "def f(x):\n    return x\n"), ("core/tests/c.py", caller)],
    )
    other = _branch(repo, base, "other", [("core/tests/note.py", '"""Note."""\n')])
    later = _branch(repo, base, "later", [("tools/h.py", "def f(x, flag=False):\n    return x\n")])
    code, out, err = _sweep(repo, base, (("later", later), ("other", other)))
    assert code == 0, err
    rows = _rows(out)
    for snippet in ("self.hook()", "self.cb(1)", "g(1)"):
        line = _line_of(caller, snippet)
        assert any(f"core/tests/c.py:{line} UNKNOWN" in row for row in rows), out
    assert "OMITTED" not in out


def test_non_py_callers_are_counted_not_read(tmp_path):
    """An extensionless script and a python -c line are counted, not read."""
    repo, base = _repo(
        tmp_path,
        [
            ("tools/h.py", "def f(x):\n    return x\n"),
            ("core/tests/c.py", "from tools.h import f\n\nf(1, flag=False)\n"),
            ("run", "#!/usr/bin/env python3\nf(0)\n"),
            ("do.sh", "python3 -c 'f(0)'\n"),
            ("do.md", "Run `python3 -c 'f(0)'`.\n"),
        ],
    )
    other = _branch(repo, base, "other", [("core/tests/note.py", '"""Note."""\n')])
    later = _branch(repo, base, "later", [("tools/h.py", "def f(x, flag=False):\n    return x\n")])
    code, out, err = _sweep(repo, base, (("later", later), ("other", other)))
    assert code == 0, err
    assert "OMITTED" not in out
    assert "not scanned: 3" in out
    assert "Traceback" not in err


def test_bad_input_exits_2():
    """Refuses a run that does not name two slices."""
    code, out, _err = _run(["python3", str(TOOL), "--base", "base"], HERE)
    assert code == 2
    assert out.strip() == "caller-sweep: input"


def test_installed_entry_with_no_argument_exits_2():
    """The installed command calls main with no arguments and gets the input line."""
    code, out, err = _run(
        ["python3", "-c", "import caller_sweep, sys; sys.exit(caller_sweep.main())"],
        HERE.parent,
    )
    assert code == 2, err
    assert out.strip() == "caller-sweep: input"
    assert "Traceback" not in err
