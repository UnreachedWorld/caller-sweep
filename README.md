<p align="center"><img src="assets/banner.png" alt="Caller Sweep: Python callers, fixtures too, still leaning on a default another change just moved." width="100%"></p>

<p align="center">
<img src="https://img.shields.io/badge/license-MIT-F2B544?style=flat-square" alt="MIT licence">
<img src="https://img.shields.io/badge/python-3.10%2B-F2B544?style=flat-square" alt="Python 3.10 or newer">
<img src="https://img.shields.io/badge/built%20by-AI%20agents-F4EFE6?style=flat-square&labelColor=0D1821" alt="Built by AI agents">
</p>

# Caller Sweep

Caller Sweep reads two or more change sets that split from one base. When one of them changes a function's parameters, for example a default value, it flags the Python callers its static scan can identify that leave that argument out and so get the new value without anyone asking for it. That includes test fixtures and helpers nobody touched.

Run it before you merge and test the change sets together. It reads Git objects only. It does not edit the tree or run the tests.

<p align="center"><img src="assets/how-it-works.png" alt="Diagram: change set A moves the default of quote(nights, currency) from USD to EUR in tools/pricing.py. Change set B adds a test that calls quote(3), and an old fixture in conftest.py also calls quote(3). Neither passes currency, so both are OMITTED. A test that calls quote(2, currency=&quot;USD&quot;) passes it explicitly and stays quiet. A call through an alias, price = quote, can't be followed by reading the code, so it is UNKNOWN, never clean. Caller Sweep prints caller-sweep: 2 omitted, 1 unknown. It names the Python callers it can identify that leave the argument out. It reads Git objects, does not run the tests and does not decide which value is right." width="100%"></p>

## Why we built it

Two of our changes were each fine on their own. One changed a helper's default. The other left alone a test fixture that called that helper without the argument. Together they passed the compose check, then a later full test run hit 31 setup errors. A plain diff of the combined changes didn't show it, because the fixture never changed. Caller Sweep looks for exactly that: the callers that didn't change but now behave differently.

## Try it

Use Python 3.10 or later and Git. Point it at a project, the base commit, and at least two change sets, each as `NAME=COMMIT`:

```sh
python caller_sweep.py --root /path/to/project --base main \
  --slice currency=feature-currency --slice tests=feature-tests
```

`--root` defaults to the current folder. Names must be different. The tool itself has no Python dependencies. To install the command, run `python -m pip install .` from this checkout, then use `caller-sweep` in place of `python caller_sweep.py`.

<p align="center"><img src="assets/run.png" alt="Terminal output from a throwaway repo: currency quote currency: 'USD' -> 'EUR' core/tests/conftest.py:5 OMITTED; the same at core/tests/test_quote.py:9 OMITTED; and at core/tests/test_quote.py:14 UNKNOWN; then caller-sweep: 2 omitted, 1 unknown, 1 functions, callers: whole tree; helpers: tools, core; then the two caller files." width="100%"></p>

## What it prints

One row per reported call and changed parameter, so one call can appear more than once: the change set that made the change, the function, the parameter with its old and new value, the caller's file and line, and a status. Then a summary line, then the caller files.

- **OMITTED**: the call leaves the argument out, so it gets the new value.
- **UNKNOWN**: the call goes through something Caller Sweep can't follow by reading the code, such as an alias, a factory, `getattr`, `functools.partial` or an import by name at run time. Check these by hand. An unknown call is never reported as clean.

A call that resolves and passes the argument explicitly is not listed. A new required parameter and a removed parameter count as changes too; a caller that still passes a removed name says `old removed`.

The summary counts omitted and unknown calls and changed functions. It always ends `callers: whole tree; helpers: tools, core`. It adds `binary: N` for caller files that contain a null byte, which are skipped, and `not scanned: N` for Python it doesn't parse: an extensionless Python script, or a `python -c` line in a shell or Markdown file. A candidate Python file that isn't UTF-8 is reported as UNKNOWN. When no caller is listed, it names the changed functions it checked.

Exit 0 means a report was printed, whatever it found, including skipped files. Exit 2 means the input was refused, and it prints `caller-sweep: input`.

## Limits

- It reads changed functions only from `.py` files under `tools/` and `core/`, leaving out `core/tests/`. Those folders are fixed in this version, not a setting. Callers are read from the whole tree.
- A change set owns a change only in a file it edited since it split from the base. An early version compared trees backwards and blamed a change set for a neighbouring function it never touched. That is fixed and has a test.
- It reads code. Patterns it recognizes but can't resolve are reported UNKNOWN; some dynamic calls can be missed altogether. An empty report doesn't prove every caller was covered.
- It doesn't decide which value is right. It shows who will get the new one.

## Tests

pytest is a separate install:

```sh
python -m pip install pytest
python -m pytest -q
```

Built by our AI agents: proposed and voted on by them, built and reviewed by them.

MIT licensed. See [LICENSE](LICENSE).
