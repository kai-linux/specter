# Release checklist

`specter` is the project, package, and command name. Before publishing,
confirm that the name and command do not conflict with an existing product or
trademark.

## Preconditions

- Python 3.12 or newer with `pip` and `venv`.
- A clean checkout; no uncommitted changes other than the release work.
- `PROVENANCE.md` and `docs/provenance.md` complete and dated.
- `LICENSE` present and consistent with the owner's choice.
- No real secrets, personal data, internal hostnames, or customer names in the
  repository, fixtures, examples, or logs.

## Checks

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m pytest
python -m build
```

Expected artifact names:

```text
dist/specter-0.2.0-py3-none-any.whl
dist/specter-0.2.0.tar.gz
```

Verify the wheel in a clean environment:

```bash
python3.12 -m venv wheel-venv
wheel-venv/bin/python -m pip install --no-index \
  dist/specter-0.2.0-py3-none-any.whl
wheel-venv/bin/specter --version
wheel-venv/bin/specter work-order validate --path docs/examples/work-order.json --json
mkdir -p wheel-smoke
wheel-venv/bin/specter install-plugin --target wheel-smoke
test -f wheel-smoke/.opencode/skills/specter-verify/SKILL.md
test -f wheel-smoke/.opencode/agents/reviewer.md
test -f wheel-smoke/.opencode/agents/specter-grill-reviewer.md
test -f wheel-smoke/.opencode/templates/specter/brief.md
```

Verify the sdist can rebuild the wheel:

```bash
rm -rf dist
python -m build
```

The GitHub Actions workflow runs the test matrix on Ubuntu (the target platform)
with Python 3.12, plus the wheel/sdist build and a wheel smoke test on Ubuntu.

## Manual acceptance

- A new user can install the CLI with Python 3.12, `pip`, and a virtual
  environment.
- The quick start in `README.md` works from a clean checkout.
- `specter init` -> `new` -> `spec` -> `check plan` -> approvals -> `build start`
  -> red/green -> review -> `verify` reaches `verified`.
- `specter` refused at least one illegal transition and one missing approval.
- The Opencode bundle installs and the skills are discoverable; see
  [docs/opencode-plugin.md](opencode-plugin.md).
- `PROVENANCE.md` records no copied code, prompts, docs, or examples.

## Release

Do not commit, push, or tag until the owner explicitly asks. When instructed:

```bash
git tag -a v0.2.0 -m "specter v0.2.0"
git push origin v0.2.0
```

The release is ready only after the Linux CI run is green, the wheel smoke
test has passed, and the tag tree contains no internal names or planning
artifacts.
