# Release Process

## Versioning Policy

homewizard-cli uses **Semantic Versioning (semver)** — `MAJOR.MINOR.PATCH`.

- **MAJOR**: Breaking changes (CLI interface changes, removed commands/options, format changes)
- **MINOR**: New features (new commands, new formatters, new options), deprecation additions
- **PATCH**: Bug fixes, documentation updates, test improvements, internal refactors

The single source of truth for version is in two places that MUST stay in sync:
- `pyproject.toml` → `project.version`
- `homewizard_cli/__init__.py` → `__version__`

A test in `tests/test_commands.py` (`test_version_matches_pyproject`) enforces this invariant.

## Version Bump Checklist

1. Run `./scripts/bump_version.sh X.Y.Z` (updates both files)
2. Add a new section in `CHANGELOG.md` for the version
3. Create a commit: `git commit -m "chore: bump version to X.Y.Z"`
4. Create a tag: `git tag vX.Y.Z`
5. Push: `git push origin main --tags`

## What a tag produces

Pushing a tag matching `v*` triggers the `Release` workflow (`.github/workflows/release.yml`),
which:

1. Builds the Python package (sdist + wheel) and inspects it
2. Verifies a CHANGELOG entry exists for the version (warning if missing)

It stops there. **This project does not publish to any package index** (issue #14), so a tag
creates no PyPI release, no container image and no GitHub release page. The release is the tag
plus the notes in `CHANGELOG.md`.

## Installing a release

Install the tag from the repository:

```bash
pip install "git+https://github.com/SwordfishTrumpet/homewizard-cli@vX.Y.Z"
```

Or build the artifacts from a checkout and install the wheel:

```bash
uv build
pip install dist/homewizard_cli-X.Y.Z-py3-none-any.whl
```

## Withdrawing a release

Delete the tag on origin first, then locally, and ship the next patch version with a CHANGELOG
entry naming the withdrawal. Never re-tag a withdrawn version. The step-by-step procedure is in
`README.md`, chapter 35.
