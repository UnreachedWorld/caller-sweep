# Copyright (c) 2026 Unreached. Licensed under the terms in LICENSE.
# What this file does: it names callers that still omit a default another
# change set changed. Callers are read from the whole tree, not only the
# tests, including a file the change set edits, at that change set's new text.
# The changed function's own definition is not a caller. The summary names the
# scope, and names a changed function when no caller row was printed. It reads
# git objects only. It does not edit the tree or run the tests.
# A change set owns a change only in a file it edited since it split from the base.
# A later base edit of a keyword-only parameter is not that older change set's change.
# A call of the class matches a changed __init__. A same-file name matches only
# a top-level function. A package re-export is followed. The summary says helpers
# are read under tools and core. A caller that is not UTF-8 is unknown.
# A new required parameter and a removed parameter are signature breaks.
# A removed name that a caller still passes says old removed.
# A positional argument does not fill a keyword-only parameter after *items.
# When both change sets edit one caller file, both texts are read.
# A change set edited a file only if it changed that file since the split.
# A relative import is resolved from the file's package, not from an unrelated tools file.
# A variable whose name is also a module file is unknown at the call.
# A caller whose text contains a null byte is skipped and counted, not parsed.
# An alias stored on an attribute, or by an annotation, is unknown at the call.
# An extensionless Python script, and a python -c line in a shell or markdown file,
# is counted as not scanned. Those files are not parsed.

import ast
import subprocess
import sys
from pathlib import Path


def main(argv=None):
    """Print omitted and unknown callers for the named slices."""
    if argv is None:
        argv = sys.argv[1:]
    found = _args(argv)
    if found is None:
        sys.stdout.write("caller-sweep: input\n")
        return 2
    root = Path(found["--root"])
    base = found["--base"]
    rows = []
    functions = 0
    named = []
    binary = set()
    unscanned = set()
    for name, sha in found["slices"]:
        changed = _changed(root, base, sha)
        if changed is None:
            sys.stdout.write("caller-sweep: input\n")
            return 2
        functions += len(changed)
        named.extend(f"{path} {qual}" for path, qual in changed)
        owned = _owned_calls(root, base, found["slices"], name, changed)
        if owned is None:
            sys.stdout.write("caller-sweep: input\n")
            return 2
        calls, found_binary, found_unscanned = owned
        binary.update(found_binary)
        unscanned.update(found_unscanned)
        for line, status, qual, change, path in calls:
            rows.append((name, qual, change, path, line, status))
    sys.stdout.write(_report(rows, functions, sorted(set(named)), len(binary), len(unscanned)))
    return 0


def _args(argv):
    """Read --base, optional --root, and at least two --slice NAME=SHA."""
    found = {"--root": ".", "--base": "", "slices": []}
    index = 0
    while index < len(argv):
        flag = argv[index]
        if flag == "--slice":
            if index + 1 >= len(argv) or "=" not in argv[index + 1]:
                return None
            name, sha = argv[index + 1].split("=", 1)
            if not name or not sha:
                return None
            found["slices"].append((name, sha))
            index += 2
            continue
        if flag not in ("--base", "--root"):
            return None
        if index + 1 >= len(argv):
            return None
        found[flag] = argv[index + 1]
        index += 2
    names = [name for name, _sha in found["slices"]]
    if not found["--base"] or len(names) < 2 or len(names) != len(set(names)):
        return None
    return found


_BAD_TEXT = object()


def _git(root, args):
    """Run one git command and return its code and text."""
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
    )
    try:
        text = done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return done.returncode, None
    return done.returncode, text


def _changed(root, base, sha):
    """Functions the slice edited since it split from the base, tests excluded."""
    code, text = _git(root, ["diff", "--name-only", base + "..." + sha, "--", "tools", "core"])
    if code != 0 or text is None:
        return None
    changed = {}
    for path in text.splitlines():
        if not path.endswith(".py") or path.startswith("core/tests/"):
            continue
        if not (path.startswith("tools/") or path.startswith("core/")):
            continue
        old = _show(root, base, path)
        new = _show(root, sha, path)
        if old is None or new is None:
            if old is None and new is None:
                return None
            continue
        for qual, changes, params in _signature_changes(old, new):
            changed[(path, qual)] = (params, changes)
    return changed


def _show(root, sha, path):
    """Return one file at one commit, or an empty string when that path is absent."""
    code, text = _git(root, ["show", sha + ":" + path])
    if text is None:
        return _BAD_TEXT
    if code != 0:
        missing = "does not exist" in text or text == ""
        # git writes the missing-path note on stderr, so stdout is empty either way
        if code != 0:
            probe, _err = _git(root, ["cat-file", "-e", sha + ":" + path])
            if probe != 0:
                return ""
            return None
        return text if not missing else ""
    return text


def _signature_changes(old_text, new_text):
    """Parameter changes for functions that exist on both sides."""
    try:
        old_map = {qual: node for qual, node in _functions(old_text)}
        new_map = {qual: node for qual, node in _functions(new_text)}
    except SyntaxError:
        return []
    found = []
    for qual, node in new_map.items():
        if qual not in old_map:
            continue
        old_params = _param_list(old_map[qual])
        new_params = _param_list(node)
        changes = _param_changes(old_params, new_params)
        if changes:
            found.append((qual, changes, _positional_names(node)))
    return found


def _positional_names(node):
    """Names a call can fill by position. Keyword-only names stay out."""
    positional = list(node.args.posonlyargs) + list(node.args.args)
    return [arg.arg for arg in positional]


def _functions(text):
    """Every function, with a dotted name so a nested helper stays distinct."""
    found = []

    def walk(nodes, prefix):
        """Record functions under this prefix."""
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = prefix + node.name
                found.append((qual, node))
                walk(node.body, qual + ".")
                continue
            if isinstance(node, ast.ClassDef):
                walk(node.body, prefix + node.name + ".")
                continue
            for child_name in ("body", "orelse", "finalbody"):
                child = getattr(node, child_name, None)
                if isinstance(child, list):
                    walk(child, prefix)
            if isinstance(node, ast.Try):
                for handler in node.handlers:
                    walk(handler.body, prefix)

    walk(ast.parse(text).body, "")
    return found


def _param_list(node):
    """Positional parameters, including positional-only, then keyword-only ones."""
    positional = list(node.args.posonlyargs) + list(node.args.args)
    listed = _with_defaults(positional, node.args.defaults)
    listed.extend(_with_defaults(node.args.kwonlyargs, node.args.kw_defaults))
    return listed


def _with_defaults(args, defaults):
    """Pair each argument with its default text, or (none) when it has none."""
    missing = len(args) - len(defaults)
    paired = []
    for index, arg in enumerate(args):
        default = None
        if index >= missing:
            slot = defaults[index - missing]
            default = None if slot is None else ast.unparse(slot)
        paired.append((arg.arg, default))
    return paired


def _param_changes(old_params, new_params):
    """Defaults that were added, removed, or rewritten, renames, and parameters whose order moved."""
    old_names = {name for name, _default in old_params}
    new_names = {name for name, _default in new_params}
    if old_names != new_names and len(old_params) == len(new_params):
        changes = []
        for (old_name, old_default), (new_name, new_default) in zip(old_params, new_params):
            if old_name != new_name:
                changes.append((new_name, old_name, new_name))
            if old_default != new_default:
                old_text = old_default if old_default is not None else "(none)"
                new_text = new_default if new_default is not None else "(required)"
                changes.append((new_name, old_text, new_text))
        return changes
    old = {name: (index, default) for index, (name, default) in enumerate(old_params)}
    new = {name: (index, default) for index, (name, default) in enumerate(new_params)}
    changes = []
    for name, (index, default) in new.items():
        if name not in old:
            shown = default if default is not None else "(required)"
            changes.append((name, "(none)", shown))
            continue
        old_index, old_default = old[name]
        if old_default != default:
            old_text = old_default if old_default is not None else "(none)"
            new_text = default if default is not None else "(required)"
            changes.append((name, old_text, new_text))
            continue
        if old_index != index and old_names == new_names:
            shown = default if default is not None else "(none)"
            changes.append((name, shown, shown))
    for name, (_index, default) in old.items():
        if name in new:
            continue
        old_text = default if default is not None else "(required)"
        changes.append((name, old_text, "old removed"))
    return changes


def _owned_calls(root, base, slices, changer, changed):
    """Calls in Python files, read at every slice that edits the file."""
    if not changed:
        return [], set(), set()
    names = set()
    for _path, qual in changed:
        names.add(qual.split(".")[-1])
        if qual.endswith(".__init__"):
            names.add(qual[: -len(".__init__")].split(".")[-1])
    names = sorted(names)
    candidates = set()
    found_at = {}
    unscanned = set()
    owners = [("base", base)] + [(name, sha) for name, sha in slices]
    for _owner, sha in owners:
        found = _grep_callers(root, sha, names)
        if found is None:
            return None
        paths, skipped = found
        unscanned.update(skipped)
        for path in paths:
            candidates.add(path)
            found_at.setdefault(path, sha)
    rows = []
    seen = set()
    binary = set()
    for path in sorted(candidates):
        fallback = _owner_commit(root, base, changer, slices, path) or found_at.get(path)
        for sha in _caller_shas(root, base, slices, changer, path, fallback):
            text = _show(root, sha, path)
            if text is None:
                return None
            if text is _BAD_TEXT:
                for line, status, qual, change in _parse_row(changed):
                    row = (line, status, qual, change, path)
                    if row in seen:
                        continue
                    seen.add(row)
                    rows.append(row)
                continue
            if text == "":
                continue
            if "\x00" in text:
                binary.add(path)
                continue
            defined = _definition_lines(text, path, changed)
            for line, status, qual, change in _scan(text, root, sha, changed, path):
                if line in defined:
                    continue
                row = (line, status, qual, change, path)
                if row in seen:
                    continue
                seen.add(row)
                rows.append(row)
    return rows, binary, unscanned


def _caller_shas(root, base, slices, changer, path, fallback):
    """The changer's text, and every other slice that edits this caller file."""
    found = []
    if _slice_edits(root, base, changer, slices, path):
        found.append(dict(slices)[changer])
    elif fallback is not None:
        found.append(fallback)
    for name, sha in slices:
        if name == changer or sha in found:
            continue
        if _commit_edits(root, base, sha, path):
            found.append(sha)
    return found


def _grep_callers(root, sha, names):
    """Python files at this commit whose text names one of the changed helpers."""
    if not names:
        return [], set()
    found = set()
    skipped = set()
    for name in names:
        code, text = _git(root, ["grep", "-l", "-F", "-e", name, sha])
        if code == 1 or text is None:
            continue
        if code != 0:
            return None
        for line in text.splitlines():
            path = line.split(":", 1)[1] if ":" in line else line
            if path.endswith(".py"):
                found.add(path)
                continue
            if _leave_unscanned(root, sha, path):
                skipped.add(path)
    return sorted(found), skipped


def _leave_unscanned(root, sha, path):
    """True when this file is an extensionless script or a python -c note."""
    base = path.rsplit("/", 1)[-1]
    if path.endswith(".sh") or path.endswith(".md"):
        code, text = _git(
            root,
            ["grep", "-l", "-F", "-e", "python -c", "-e", "python3 -c", sha, "--", path],
        )
        return code == 0 and bool(text)
    if "." in base:
        return False
    code, text = _git(root, ["show", sha + ":" + path])
    if not isinstance(text, str) or text == "":
        return False
    first = text.split("\n", 1)[0]
    return first.startswith("#!") and "python" in first


def _owner_commit(root, base, changer, slices, path):
    """The other slice that edits this test, else the base, else a slice that only has the file."""
    for name, sha in slices:
        if name == changer:
            continue
        if _commit_edits(root, base, sha, path):
            return sha
    if _exists(root, base, path):
        return base
    for name, sha in slices:
        if name == changer:
            continue
        if _exists(root, sha, path):
            return sha
    return None


def _slice_edits(root, base, changer, slices, path):
    """True when the slice that changed the helper also edits this test file."""
    sha = dict(slices)[changer]
    return _commit_edits(root, base, sha, path)


def _commit_edits(root, base, sha, path):
    """True when this slice edited the path since it split from the base."""
    code, text = _git(root, ["diff", "--name-only", base + "..." + sha, "--", path])
    if code != 0 or text is None:
        return False
    return path in text.splitlines()


def _exists(root, sha, path):
    """True when the commit contains this path."""
    code, _text = _git(root, ["cat-file", "-e", sha + ":" + path])
    return code == 0


def _parse_row(changed):
    """One unknown row when a caller file does not parse."""
    for key, (_params, changes) in changed.items():
        if not changes:
            continue
        name, old, new = changes[0]
        return [(1, "UNKNOWN", key[1], (name, old, new))]
    return []


def _definition_lines(text, path, changed):
    """Lines where the changed helpers in this file are defined."""
    try:
        found = _functions(text)
    except SyntaxError:
        return set()
    lines = set()
    for qual, node in found:
        if (path, qual) in changed:
            lines.add(node.lineno)
    return lines


def _scan(text, root, sha, changed, path):
    """Resolved omissions, and unresolved ways of reaching the same helper."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return _parse_row(changed)
    env = {
        "direct": {},
        "alias": {},
        "modules": {},
        "star": set(),
        "factories": {},
        "local": set(),
        "vars": set(),
        "attrs": {},
        "here": path,
    }
    found = []
    _walk(tree.body, env, found, changed, root, sha)
    return found


def _walk(stmts, env, found, changed, root, sha):
    """Visit one block in order so a binding is visible to the next line."""
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _visit_header(stmt, env, found, changed, root, sha)
            changed_here = (
                isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                and _same_file_key(stmt.name, env.get("here"), changed)
            )
            if not changed_here:
                env["local"].add(stmt.name)
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                returned = _return_name(stmt)
                if returned in env["direct"]:
                    env["factories"][stmt.name] = env["direct"][returned]
            child = _child(env)
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _bind_params(stmt, child)
            _walk(stmt.body, child, found, changed, root, sha)
            continue
        if isinstance(stmt, ast.Import):
            _bind_import(stmt, env, root, sha)
        elif isinstance(stmt, ast.ImportFrom):
            _bind_from(stmt, env, root, sha)
        elif isinstance(stmt, ast.Assign):
            _bind_assign(stmt, env, root, sha, changed)
        elif isinstance(stmt, ast.AnnAssign):
            _bind_annassign(stmt, env, changed)
        if isinstance(stmt, (ast.If, ast.For, ast.While)):
            _note_calls(_header_expr(stmt), env, found, changed, root, sha)
            _walk(stmt.body, env, found, changed, root, sha)
            _walk(stmt.orelse, env, found, changed, root, sha)
            continue
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                _note_calls(item.context_expr, env, found, changed, root, sha)
            _walk(stmt.body, env, found, changed, root, sha)
            continue
        if isinstance(stmt, ast.Try):
            _walk(stmt.body, env, found, changed, root, sha)
            for handler in stmt.handlers:
                _walk(handler.body, env, found, changed, root, sha)
            _walk(stmt.orelse, env, found, changed, root, sha)
            _walk(stmt.finalbody, env, found, changed, root, sha)
            continue
        _calls_in(stmt, env, found, changed, root, sha)


def _bind_params(stmt, env):
    """Parameters hide a helper of the same name inside this function."""
    args = stmt.args
    named = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
    if args.vararg is not None:
        named.append(args.vararg)
    if args.kwarg is not None:
        named.append(args.kwarg)
    for arg in named:
        env["local"].add(arg.arg)


def _header_expr(stmt):
    """The test or iterator of a branch, which is not part of its body."""
    if isinstance(stmt, (ast.If, ast.While)):
        return stmt.test
    return stmt.iter


def _visit_header(stmt, env, found, changed, root, sha):
    """Calls written in a decorator or a default, seen from the outer block."""
    for deco in stmt.decorator_list:
        _note_calls(deco, env, found, changed, root, sha)
    args = getattr(stmt, "args", None)
    if args is None:
        return
    for default in list(args.defaults) + [item for item in args.kw_defaults if item is not None]:
        _note_calls(default, env, found, changed, root, sha)


def _note_calls(node, env, found, changed, root, sha):
    """Record this node when it is a call or a passed helper, then the calls inside it."""
    if isinstance(node, ast.Call):
        _call(node, env, found, changed, root, sha)
    else:
        _value_ref(node, env, found, changed, root, sha)
    _calls_in(node, env, found, changed, root, sha)


def _child(env):
    """A block-local copy of the bindings."""
    return {
        "direct": dict(env["direct"]),
        "alias": dict(env["alias"]),
        "modules": dict(env["modules"]),
        "star": set(env["star"]),
        "factories": dict(env["factories"]),
        "local": set(env["local"]),
        "vars": set(env.get("vars", ())),
        "attrs": env.setdefault("attrs", {}),
        "here": env.get("here"),
    }


def _bind_import(stmt, env, root, sha):
    """Remember a module import so module.helper can be resolved."""
    for alias in stmt.names:
        path = _module_path(root, sha, alias.name)
        if not path:
            continue
        if alias.asname:
            env["modules"][alias.asname] = path
            continue
        if "." not in alias.name:
            env["modules"][alias.name] = path


def _bind_from(stmt, env, root, sha):
    """Remember a from-import, including an alias, a star, and a relative import."""
    if stmt.level:
        path = _relative_path(root, sha, env.get("here"), stmt.level, stmt.module)
    elif stmt.module is None:
        return
    else:
        path = _module_path(root, sha, stmt.module)
    for alias in stmt.names:
        if alias.name == "*":
            if path:
                env["star"].add(path)
            continue
        local = alias.asname or alias.name
        if path:
            bound_path, bound_name = _follow_export(root, sha, path, alias.name)
            env["direct"][local] = (bound_path, bound_name)
            env["alias"].pop(local, None)


def _bind_assign(stmt, env, root, sha, changed):
    """A variable that holds the helper is unknown when it is later called."""
    if len(stmt.targets) != 1:
        return
    target = stmt.targets[0]
    if isinstance(target, ast.Attribute):
        _remember_attr(target.attr, stmt.value, env, changed)
        return
    if not isinstance(target, ast.Name):
        return
    name = target.id
    env["vars"].add(name)
    env["modules"].pop(name, None)
    if isinstance(stmt.value, ast.Name) and stmt.value.id in env["direct"]:
        env["alias"][name] = env["direct"][stmt.value.id]
        env["direct"].pop(name, None)
        _remember_attr(name, stmt.value, env, changed)
        return
    if isinstance(stmt.value, ast.Name) and stmt.value.id in env["alias"]:
        env["alias"][name] = env["alias"][stmt.value.id]
        env["direct"].pop(name, None)
        _remember_attr(name, stmt.value, env, changed)
        return
    _resolved, key = _lookup_chain(_chain(stmt.value), env, root, sha, changed)
    if key in changed:
        env["alias"][name] = key
        env["direct"].pop(name, None)
        return
    if isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name):
        key = env["factories"].get(stmt.value.func.id)
        if key in changed:
            env["alias"][name] = key
            env["direct"].pop(name, None)
            return
    env["direct"].pop(name, None)
    env["alias"].pop(name, None)


def _bind_annassign(stmt, env, changed):
    """An annotated name that holds the helper is unknown when it is called."""
    if not isinstance(stmt.target, ast.Name) or stmt.value is None:
        return
    key = _saved_key(stmt.value, env, changed)
    if key is None:
        return
    env["alias"][stmt.target.id] = key
    env["direct"].pop(stmt.target.id, None)
    env["attrs"][stmt.target.id] = key


def _remember_attr(attr, value, env, changed):
    """Remember an attribute name that holds a changed helper."""
    key = _saved_key(value, env, changed)
    if key is None:
        return
    env["attrs"][attr] = key


def _saved_key(value, env, changed):
    """The changed helper this value names, when it names one."""
    if not isinstance(value, ast.Name):
        return None
    key = env["direct"].get(value.id)
    if key is None:
        key = env["alias"].get(value.id)
    if key in changed:
        return key
    return None


def _chain(node):
    """The name parts of a nested attribute, or None when the root is not a name."""
    parts = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if not isinstance(cur, ast.Name):
        return None
    parts.append(cur.id)
    parts.reverse()
    return parts


def _lookup_chain(parts, env, root, sha, changed):
    """Whether a chain names a module, and the changed function when it is one."""
    if not parts or len(parts) < 2:
        return False, None
    attr = parts[-1]
    head = parts[0]
    if len(parts) == 2 and head in env["modules"]:
        path, attr = _follow_export(root, sha, env["modules"][head], attr)
        key = (path, attr)
        if key in changed:
            return True, key
        return True, None
    if head in env.get("vars", ()):
        return False, None
    path = _module_path(root, sha, ".".join(parts[:-1]))
    if not path:
        return False, None
    key = (path, attr)
    if key in changed:
        return True, key
    return True, None


def _return_name(node):
    """The name a function returns, when that is the whole function body."""
    names = [stmt.value.id for stmt in node.body if isinstance(stmt, ast.Return) and isinstance(getattr(stmt, "value", None), ast.Name)]
    if len(names) == 1:
        return names[0]
    return None


def _calls_in(node, env, found, changed, root, sha):
    """Calls in this statement, not calls inside a nested function."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(child, ast.Call):
            _call(child, env, found, changed, root, sha)
            for arg in child.args:
                _value_ref(arg, env, found, changed, root, sha)
            for keyword in child.keywords:
                if keyword.value is not None:
                    _value_ref(keyword.value, env, found, changed, root, sha)
        elif isinstance(child, (ast.List, ast.Tuple, ast.Set)):
            for elt in child.elts:
                _value_ref(elt, env, found, changed, root, sha)
        elif isinstance(child, ast.Dict):
            for value in child.values:
                if value is not None:
                    _value_ref(value, env, found, changed, root, sha)
        _calls_in(child, env, found, changed, root, sha)


def _value_ref(node, env, found, changed, root, sha):
    """A changed helper passed as a value is unknown at this line."""
    if isinstance(node, ast.Starred):
        _value_ref(node.value, env, found, changed, root, sha)
        return
    if isinstance(node, ast.Name):
        if node.id in env["local"]:
            return
        key = env["direct"].get(node.id) or env["alias"].get(node.id)
        if key in changed:
            _emit_at(node.lineno, key, changed, found, "UNKNOWN")
        return
    if isinstance(node, ast.Attribute):
        _resolved, key = _lookup_chain(_chain(node), env, root, sha, changed)
        if key in changed:
            _emit_at(node.lineno, key, changed, found, "UNKNOWN")


def _call(call, env, found, changed, root, sha):
    """Record an omission, or an unresolved reach of a changed helper."""
    func = call.func
    if isinstance(func, ast.Name):
        _call_name(call, func.id, env, found, changed)
        return
    if isinstance(func, ast.Attribute):
        saved = env.get("attrs", {}).get(func.attr)
        if saved in changed:
            _emit(call, saved, changed, found, "UNKNOWN")
            return
        module_name = _dynamic_module(func.value)
        if module_name is not None:
            _call_dynamic(call, func.attr, module_name, changed, found, root, sha)
            return
        resolved, key = _lookup_chain(_chain(func), env, root, sha, changed)
        if key in changed:
            _classify(call, key, changed, found, "OMITTED")
            return
        if resolved:
            return
        for changed_key in changed:
            if changed_key[1].split(".")[-1] == func.attr:
                _emit(call, changed_key, changed, found, "UNKNOWN")
                return
        return
    if isinstance(func, ast.Call):
        inner = func.func
        if isinstance(inner, ast.Name) and inner.id == "getattr":
            _call_getattr(call, func, changed, found)
            return
        by_name = isinstance(inner, ast.Name) and inner.id == "partial"
        by_attr = isinstance(inner, ast.Attribute) and inner.attr == "partial"
        if by_name or by_attr:
            _call_partial(call, func, env, found, changed)
            return
        if isinstance(inner, ast.Name):
            key = env["factories"].get(inner.id)
            if key in changed:
                _emit(call, key, changed, found, "UNKNOWN")
        return


def _dynamic_module(node):
    """The module string in import_module(...), or None when this is not that call."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    by_name = isinstance(func, ast.Name) and func.id == "import_module"
    by_attr = isinstance(func, ast.Attribute) and func.attr == "import_module"
    if not by_name and not by_attr:
        return None
    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        return node.args[0].value
    return ""


def _call_dynamic(call, attr, module_name, changed, found, root, sha):
    """A helper reached through import_module is unknown."""
    path = _module_path(root, sha, module_name) if module_name else None
    if path and (path, attr) in changed:
        _emit(call, (path, attr), changed, found, "UNKNOWN")
        return
    if path:
        return
    for key in changed:
        if key[1].split(".")[-1] == attr:
            _emit(call, key, changed, found, "UNKNOWN")


def _same_file_key(name, path, changed):
    """The changed top-level helper in this file with this exact name."""
    if not path or not name or "." in name:
        return None
    key = (path, name)
    if key in changed:
        return key
    return None


def _init_key(path, name, changed):
    """The changed __init__ of a class called by this bare name."""
    if not path or not name:
        return None
    key = (path, name + ".__init__")
    if key in changed:
        return key
    return None


def _follow_export(root, sha, path, name):
    """Follow a package __init__ that imports this name."""
    seen = set()
    while path and path.endswith("/__init__.py") and path not in seen:
        seen.add(path)
        text = _show(root, sha, path)
        if not isinstance(text, str) or text == "":
            break
        try:
            tree = ast.parse(text)
        except SyntaxError:
            break
        exported = _exported_name(tree, name)
        if exported is None:
            break
        module, imported = exported
        resolved = _module_path(root, sha, module)
        if not resolved:
            break
        path = resolved
        name = imported
    return path, name


def _exported_name(tree, name):
    """The module and original name a package imports this name from."""
    for stmt in tree.body:
        if not isinstance(stmt, ast.ImportFrom) or stmt.module is None or stmt.level:
            continue
        for alias in stmt.names:
            if (alias.asname or alias.name) == name:
                return stmt.module, alias.name
    return None


def _call_name(call, name, env, found, changed):
    """A bare name is a direct call, a variable, a star import, or an unresolved name."""
    if name in env["local"]:
        return
    if name in env["alias"]:
        _emit(call, env["alias"][name], changed, found, "UNKNOWN")
        return
    if name in env["direct"]:
        key = env["direct"][name]
        if key in changed:
            _classify(call, key, changed, found, "OMITTED")
            return
        ctor = _init_key(key[0], key[1], changed)
        if ctor is not None:
            _classify(call, ctor, changed, found, "OMITTED", skip_self=True)
        return
    for path in env["star"]:
        key = (path, name)
        if key in changed:
            _emit(call, key, changed, found, "UNKNOWN")
            return
    key = _same_file_key(name, env.get("here"), changed)
    if key in changed:
        _classify(call, key, changed, found, "OMITTED")
        return
    ctor = _init_key(env.get("here"), name, changed)
    if ctor is not None:
        _classify(call, ctor, changed, found, "OMITTED", skip_self=True)
        return
    for key in changed:
        if key[1].split(".")[-1] == name:
            _emit(call, key, changed, found, "UNKNOWN")
            return


def _call_getattr(call, inner, changed, found):
    """getattr(module, "helper") is unknown even when the string matches."""
    if len(inner.args) < 2 or not isinstance(inner.args[1], ast.Constant):
        return
    if not isinstance(inner.args[1].value, str):
        return
    for key in changed:
        if key[1].split(".")[-1] == inner.args[1].value:
            _emit(call, key, changed, found, "UNKNOWN")


def _call_partial(call, inner, env, found, changed):
    """functools.partial of the helper is unknown."""
    if not inner.args or not isinstance(inner.args[0], ast.Name):
        return
    name = inner.args[0].id
    key = env["direct"].get(name) or env["alias"].get(name)
    if key in changed:
        _emit(call, key, changed, found, "UNKNOWN")


def _classify(call, key, changed, found, status, skip_self=False):
    """An explicit argument is quiet. A splash of arguments is unknown."""
    params, changes = changed[key]
    if skip_self and params and params[0] == "self":
        params = params[1:]
    if any(keyword.arg is None for keyword in call.keywords) or _has_star(call):
        _emit(call, key, changed, found, "UNKNOWN")
        return
    bound = set()
    for index, _arg in enumerate(call.args):
        if index < len(params):
            bound.add(params[index])
    for keyword in call.keywords:
        if keyword.arg:
            bound.add(keyword.arg)
    for name, old, new in changes:
        passed = name in bound
        if new == "old removed":
            passed = not passed
        if not passed:
            found.append((call.lineno, status, key[1], (name, old, new)))


def _has_star(call):
    """True when a call unpacks a list or a dict into the arguments."""
    return any(isinstance(arg, ast.Starred) for arg in call.args)


def _emit(call, key, changed, found, status):
    """One unknown row for each changed parameter of this helper."""
    _emit_at(call.lineno, key, changed, found, status)


def _emit_at(line, key, changed, found, status):
    """One row at this line for each changed parameter of this helper."""
    _params, changes = changed[key]
    for name, old, new in changes:
        found.append((line, status, key[1], (name, old, new)))


def _relative_path(root, sha, here, level, module):
    """The file a relative import names, counted from this file's package."""
    if not here or level < 1:
        return None
    parts = here.split("/")[:-1]
    climb = level - 1
    if climb > len(parts):
        return None
    if climb:
        parts = parts[:-climb]
    if module:
        parts.extend(module.split("."))
    if not parts:
        return None
    stem = "/".join(parts)
    for candidate in (stem + ".py", stem + "/__init__.py"):
        if _exists(root, sha, candidate):
            return candidate
    return None


def _module_path(root, sha, module):
    """tools/helper.py for tools.helper, and tools, core, or core/tests for a bare name."""
    if not module:
        return None
    relative = module.replace(".", "/") + ".py"
    if relative.startswith("tools/") or relative.startswith("core/"):
        candidates = [relative]
    else:
        candidates = [relative, "tools/" + relative, "core/" + relative, "core/tests/" + relative]
    candidates.append(module.replace(".", "/") + "/__init__.py")
    for path in candidates:
        if _exists(root, sha, path):
            return path
    return None


def _report(rows, functions, named, binary=0, unscanned=0):
    """Rows, the count line, and the caller files."""
    omitted = sum(1 for row in rows if row[5] == "OMITTED")
    unknown = sum(1 for row in rows if row[5] == "UNKNOWN")
    lines = []
    for name, func, change, path, line, status in sorted(rows):
        param, old, new = change
        lines.append(f"{name} {func} {param}: {old} -> {new} {path}:{line} {status}")
    summary = f"caller-sweep: {omitted} omitted, {unknown} unknown, {functions} functions"
    if not rows and named:
        summary += ": " + ", ".join(named)
    if binary:
        summary += f", binary: {binary}"
    if unscanned:
        summary += f", not scanned: {unscanned}"
    summary += ", callers: whole tree; helpers: tools, core"
    lines.append(summary)
    paths = sorted({row[3] for row in rows})
    lines.extend(paths)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
