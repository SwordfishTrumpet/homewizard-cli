"""The repository's checks are discoverable by tooling (issue #46).

`scripts/context.sh` reads commands from a root `package.json`, so without one
every pipeline gate reported "this repository defines no 'lint' command".
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_package_json_exposes_the_documented_commands():
    scripts = json.loads((ROOT / "package.json").read_text())["scripts"]
    assert "pytest tests/" in scripts["test"]
    assert "ruff check" in scripts["lint"]
    assert "mypy --check-untyped-defs" in scripts["typecheck"]
    assert "pytest" in scripts["test:fast"]


def test_package_lock_declares_npm_so_the_snapshot_reads_these_scripts():
    # context.sh resolves the package manager in a fixed order, and
    # pyproject.toml (pip) comes before nothing: the lock file is what tells it
    # to run these scripts through npm.
    lock = json.loads((ROOT / "package-lock.json").read_text())
    assert lock["lockfileVersion"] == 3
    assert lock["packages"][""]["name"] == "homewizard-cli"


# ── #31: the image is built from the checkout ─────────────────


def test_dockerfile_installs_the_build_context():
    import re

    text = (ROOT / "Dockerfile").read_text()
    assert re.search(r"^\s*(COPY|ADD)\b", text, re.MULTILINE), "no build context"
    assert re.search(r"pip[^\n;]*install[^\n;]*\s\.(?:\s|$)", text), (
        "the image must install the copied source, not a release from the index"
    )


# ── #32: the mypy hook can resolve what it checks ─────────────


def test_mypy_hook_declares_every_third_party_import():
    """#32: an isolated hook env missing a dependency fails every commit."""
    import ast
    import re
    import sys

    config = (ROOT / ".pre-commit-config.yaml").read_text()
    start = config.find("mirrors-mypy")
    assert start >= 0
    end = config.find("\n  - repo:", start)
    block = config[start : end if end > 0 else len(config)]

    declared = set()
    match = re.search(r"additional_dependencies:\s*\n((?:\s*-\s*\S+\s*\n?)+)", block)
    if match:
        for item in re.findall(r"-\s*(\S+)", match.group(1)):
            name = re.split(r"[<>=!~\[; ]", item, maxsplit=1)[0]
            declared.add(name.lower().replace("-", "_"))

    alias = {"paho": "paho_mqtt", "typing_extensions": "typing_extensions"}
    first_party = {"homewizard_cli", "tests", "conftest"}
    imported = set()
    for path in list(ROOT.glob("homewizard_cli/**/*.py")) + list(
        ROOT.glob("tests/**/*.py")
    ):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    imported.add(a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])

    missing = sorted(
        name
        for name in imported
        if name not in sys.stdlib_module_names
        and name not in first_party
        and name not in declared
        and alias.get(name, name) not in declared
    )
    assert missing == [], f"mypy hook cannot import {missing}"


# ── #55: the tag workflow builds and verifies, it does not publish ──


def test_release_workflow_does_not_publish_to_pypi():
    """#55: the PyPI step failed on every tag by the owner's decision."""
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    assert "gh-action-pypi-publish" not in workflow
    assert "id-token: write" not in workflow, "the publish step's OIDC grant is unused"


def test_release_workflow_still_builds_and_verifies_the_tag():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    assert "build-and-inspect-python-package" in workflow
    assert "CHANGELOG.md" in workflow


# ── #56: a release can be withdrawn, not just cut ─────────────────


def test_readme_documents_withdrawing_a_release():
    """#56: tag deletion, the patch release and the consumer instruction."""
    readme = (ROOT / "README.md").read_text()
    assert "withdrawing a release" in readme.lower()

    heading = readme.lower().index("### withdrawing a release")
    section = readme[heading:]
    assert "git push origin --delete" in section, "no origin tag deletion"
    assert "git tag -d" in section, "no local tag deletion"
    assert "patch" in section.lower(), "no patch-release step"
    assert "homewizard-cli --version" in section, "no instruction for a consumer"


def test_readme_no_longer_calls_the_pypi_step_a_leftover():
    readme = (ROOT / "README.md").read_text()
    assert "PyPI step is a known leftover" not in readme


# ── #68, #70: the container image ─────────────────────────────


def test_dockerfile_runs_as_a_non_root_user():
    import re

    text = (ROOT / "Dockerfile").read_text()
    user = re.search(r"^USER\s+(?!root\b)([0-9]+(?::[0-9]+)?)\s*$", text, re.MULTILINE)
    assert user, "the image must switch to an explicit non-root uid"
    assert int(user.group(1).split(":")[0]) > 0
    entry = re.search(r"^ENTRYPOINT\b", text, re.MULTILINE)
    assert entry and user.start() < entry.start(), "USER must precede ENTRYPOINT"


def test_dockerfile_pins_the_base_image_by_digest():
    import re

    text = (ROOT / "Dockerfile").read_text()
    froms = re.findall(r"^FROM\s+(\S+)", text, re.MULTILINE)
    assert froms, "the Dockerfile has no FROM"
    for image in froms:
        assert "@sha256:" in image, f"{image} floats on a mutable tag"


# ── #69: the docs and the release workflow agree ──────────────


def test_docs_do_not_promise_a_package_index():
    readme = (ROOT / "README.md").read_text()
    releasing = (ROOT / "RELEASING.md").read_text()
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()

    publishes = "pypi-publish" in workflow or "twine upload" in workflow
    if publishes:
        return

    offenders = [
        line
        for line in readme.splitlines()
        if "pip install" in line and "homewizard-cli" in line and "git+" not in line
    ]
    assert offenders == [], f"README installs from an index: {offenders[:2]}"
    assert "twine upload" not in releasing
    assert "publishes to PyPI" not in releasing.lower() or "does not publish" in (
        releasing.lower()
    )


# ── #71: the documented setup installs the tools the checks need


def test_documented_setup_installs_the_dev_extra():
    readme = (ROOT / "README.md").read_text()
    assert "uv sync --extra dev" in readme
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert "[project.optional-dependencies]" in pyproject
    assert "ruff" in pyproject
