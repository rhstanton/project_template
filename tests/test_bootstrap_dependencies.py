"""Check the frozen and pip installs produced by the template's bootstrap."""

import re
import shutil
import subprocess
import sys
import tomllib
from importlib.util import find_spec
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bootstrap import update_pyproject  # noqa: E402

HAS_JULIA = (ROOT / "env/Project.toml").is_file()


def packages(path):
    return {p["name"]: p for p in tomllib.loads(path.read_text())["package"]}


@pytest.mark.skipif(
    (ROOT / "template-origin.toml").exists(), reason="needs full template"
)
def test_remove_julia_keeps_all_other_pins(tmp_path):
    for name in ("pyproject.toml", "uv.lock", "env/requirements/base.txt"):
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    before = packages(tmp_path / "uv.lock")
    update_pyproject(tmp_path, remove_julia=True)
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())["project"]
    assert not any(dep.startswith("juliacall") for dep in project["dependencies"])
    after = packages(tmp_path / "uv.lock")
    assert before.keys() - after.keys() == {
        "juliacall",
        "juliapkg",
        "filelock",
        "semver",
        "tomlkit",
    }
    assert "tomli" in after  # Also required by the project.
    for name, package in after.items():
        if package["source"].get("virtual") == ".":
            for items in (
                package["dependencies"],
                package["metadata"]["requires-dist"],
            ):
                assert "juliacall" not in {item["name"] for item in items}
        else:
            assert package == before[name]

    export = (tmp_path / "env/requirements/base.txt").read_text()
    assert "juliacall" not in export and "juliapkg" not in export
    pins = dict(re.findall(r"^([\w.-]+)==([^\s;]+)", export, re.MULTILINE))
    assert pins == {
        name: p["version"] for name, p in after.items() if "registry" in p["source"]
    }
    original = (ROOT / "env/requirements/base.txt").read_text()
    for block in re.split(r"(?m)(?=^[\w.-]+==)", export)[1:]:
        assert block.partition("    # via")[0] in original


@pytest.mark.parametrize("folder,target", [(".", "verify"), ("env", "python-check")])
def test_only_julia_projects_probe_the_bridge(folder, target):
    plan = subprocess.check_output(["make", "-n", target], cwd=ROOT / folder, text=True)
    assert ("import juliacall" in plan) == HAS_JULIA


@pytest.mark.needs_env
def test_bridge_absent_without_julia():
    if HAS_JULIA or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        pytest.skip("needs the generated project's own Python-only environment")
    for name in ("juliacall", "juliapkg"):
        assert find_spec(name) is None
