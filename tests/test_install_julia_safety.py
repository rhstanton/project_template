"""The Julia install's invariants, checked in its source and by running it.

env/scripts/install_julia.py sets up Julia through juliacall. Each property below
is easy to lose in a refactor and corresponds to a breakage that actually
happened, here or in fire, where this machinery was hardened first. fire's
October 26, 2026 fixes (its tag `julia-gpu-last`) were ported on 2026-11-04.

1. JULIA_LOAD_PATH IS CLEARED BEFORE THE BOOTSTRAP.

   env.sh exports JULIA_LOAD_PATH so both projects are visible at run time, and
   runpython sources it before this script runs. But that variable REPLACES the
   load path wholesale, overriding the `--project=<depot>` juliapkg passes when
   it bootstraps PythonCall -- so the bootstrap resolves against env/ instead.
   In fire, pixi_jll went 0.63.2+0 -> 0.76.2+0 on 2026-08-13 and a clean clone
   died with "Package pixi_jll is required but does not seem to be installed"
   -- it WAS installed, at a version the manifest did not name.

2. THE INSTALL ONLY INSTANTIATES, AND NOTHING TOUCHES env/Manifest.toml.

   A project made from this template commits its manifest, and that file is the
   pin. Every way this script has displaced it has lost it:

   - the bootstrap hid it for the juliacall import and then DELETED it "to let
     Pkg.instantiate() generate a fresh one" (fixed 2026-08-16 by restoring it);
   - the failure retry deleted it so it could resolve afresh, then (2026-08-18)
     moved it aside and announced that the result was not a reproduction. In
     fire, whose install also ran Pkg.resolve(), a retroactive registry edit
     made resolve fail on every fresh build from 2026-08-16, the retry
     re-resolved about 75 packages, and the build reported success;
   - the bootstrap hide, restored by an atexit handler, could still strand the
     pin: macOS 27 SIGKILLs processes loading fresh package images, the
     juliacall import loads PythonCall's, and atexit does not run on SIGKILL.
     The hide guarded nothing once JULIA_LOAD_PATH was cleared, so on
     2026-11-04 it went too.

   Pkg.add is allowed in one place: the machine-local gpu-env, which nothing
   pins.

3. A FAILED INSTALL IS RETRIED UP TO TEN TIMES, EACH OVER A CLEARED CACHE.

   On macOS 27 the kernel intermittently kills a Julia process loading a package
   image it has just compiled, and a rejected image stays rejected: in fire,
   six retries over the same cache failed on the same 84 packages, while every
   retry over a cleared cache was a fresh draw. About 60% of cold attempts were
   killed (10 of 16); ten attempts leave under a 1% chance of failing.

4. A BUNDLED JULIA AT THE WRONG VERSION IS REPLACED -- IF ONE IS PINNED.

   juliapkg does not check the version of a Julia handed to it as
   PYTHON_JULIAPKG_EXE, so a depot built under an older pin kept its old Julia
   (fire, 2026-10-26: 1.12.4 running against a 1.12.6 pin). The template's
   juliapkg.json pins no Julia, and fire's code raised KeyError on such a file;
   here the check runs only when there is an exact pin to compare against.

5. A BOOTSTRAP THAT RESOLVES WITHOUT INSTALLING IS REPAIRED, NOT FATAL.

   juliapkg does registry-update, add, resolve and precompile in one command. If
   the registry moves mid-flight, precompile runs against a dependency recorded
   but not installed. Julia's own error names the fix, and Pkg.instantiate() is
   idempotent, so the script runs it and retries the import once.

HOW THEY ARE CHECKED

Structure is read from the source with comments and docstrings removed, because
the script explains its absent constructs in prose and a naive search matches the
explanation (code_without_prose() in test_environment_contract.py says more).
Behavior is checked by running the real script in a throwaway tree, with a
stand-in juliacall module and stand-in julia executables: no Julia is installed,
nothing is downloaded, and this checkout's .julia/ is never touched.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_environment_contract import code_without_prose

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALLER = REPO_ROOT / "env" / "scripts" / "install_julia.py"

pytestmark = pytest.mark.julia


@pytest.fixture(scope="module")
def source() -> str:
    return INSTALLER.read_text()


@pytest.fixture(scope="module")
def code(source) -> str:
    return code_without_prose(source)


# --- the throwaway tree ------------------------------------------------------

# Stand-in for juliacall. Importing it records the PYTHON_JULIAPKG_EXE the real
# import would have handed to juliapkg, then answers the two questions the
# installer asks Julia.
FAKE_JULIACALL = """
import os
from pathlib import Path

Path(os.environ["FAKE_RECORD"]).write_text(os.environ.get("PYTHON_JULIAPKG_EXE", ""))


class _Cmd:
    def __init__(self, exe):
        self.exec = [exe]


class _Main:
    def seval(self, code):
        if code == "VERSION":
            return "1.12.6"
        return _Cmd(os.environ["FAKE_JULIA"])


Main = _Main()
"""

# Stand-in for the Julia that installs packages, failing the way macOS 27 does:
# a failed attempt leaves a "rejected" image in the compiled cache, and while it
# is there every later attempt fails too. It succeeds once it has been called
# more than FAKE_FAILS times AND the cache holds no rejected file.
FAKE_JULIA = """#!/bin/bash
d="$JULIA_DEPOT_PATH"
n=$(( $(cat "$d/calls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$d/calls"
[ -e "$d/compiled/rejected" ] && exit 1
if [ "$n" -le "${FAKE_FAILS:-0}" ]; then
  mkdir -p "$d/compiled"; touch "$d/compiled/rejected"; exit 1
fi
exit 0
"""

# Stand-in for a bundled Julia: the installer only ever asks it print(VERSION).
FAKE_BUNDLED = """#!/bin/bash
printf '%s' "$FAKE_BUNDLED_VERSION"
"""

MANIFEST = b'julia_version = "1.12.6"\nmanifest_format = "2.0"\n# the pin\n'
NO_JULIA_PIN = {"packages": {"PythonCall": {"version": "=0.9.34"}}}


def make_tree(tmp_path: Path, juliapkg: dict) -> Path:
    root = tmp_path / "proj"
    scripts = root / "env" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(INSTALLER, scripts / "install_julia.py")
    (root / "env" / "juliapkg.json").write_text(json.dumps(juliapkg))
    (root / "env" / "Manifest.toml").write_bytes(MANIFEST)
    (root / ".julia").mkdir()
    (tmp_path / "fake" / "juliacall").mkdir(parents=True)
    (tmp_path / "fake" / "juliacall" / "__init__.py").write_text(FAKE_JULIACALL)
    julia = tmp_path / "bin" / "julia"
    julia.parent.mkdir()
    julia.write_text(FAKE_JULIA)
    julia.chmod(0o755)
    return root


def add_bundled_julia(root: Path) -> Path:
    """A depot as an earlier build left it: binary, juliapkg's meta and manifest."""
    exe = root / ".julia" / "pyjuliapkg" / "install" / "bin" / "julia"
    exe.parent.mkdir(parents=True)
    exe.write_text(FAKE_BUNDLED)
    exe.chmod(0o755)
    (root / ".julia" / "pyjuliapkg" / "meta.json").write_text("{}")
    (root / ".julia" / "Manifest.toml").write_text("# juliapkg's own project\n")
    return exe


def run_installer(
    root: Path,
    *,
    fails: int = 0,
    bundled_version: str = "",
    inherited_exe: str | None = None,
) -> tuple[subprocess.CompletedProcess, int, str]:
    """Run the copied installer; return the result, install attempts, and the
    PYTHON_JULIAPKG_EXE that juliacall would have seen."""
    tmp = root.parent
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("JULIA", "PYTHON_JULIA")) and k != "PYTHONPATH"
    }
    env.update(
        PYTHONPATH=str(tmp / "fake"),
        PYTHONIOENCODING="utf-8",
        FAKE_JULIA=str(tmp / "bin" / "julia"),
        FAKE_FAILS=str(fails),
        FAKE_BUNDLED_VERSION=bundled_version,
        FAKE_RECORD=str(tmp / "juliacall-saw"),
    )
    if inherited_exe is not None:
        env["PYTHON_JULIAPKG_EXE"] = inherited_exe
    result = subprocess.run(
        [sys.executable, str(root / "env" / "scripts" / "install_julia.py")],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls_file = root / ".julia" / "calls"
    calls = int(calls_file.read_text()) if calls_file.exists() else 0
    record = tmp / "juliacall-saw"
    saw = record.read_text() if record.exists() else "<juliacall never imported>"
    return result, calls, saw


def attempts_constant() -> int:
    for node in ast.parse(INSTALLER.read_text()).body:
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(t, ast.Name) and t.id == "JULIA_INSTALL_ATTEMPTS"
                for t in node.targets
            )
            and isinstance(node.value, ast.Constant)
        ):
            return int(node.value.value)
    raise AssertionError("JULIA_INSTALL_ATTEMPTS is not a module-level constant")


# --- 1. load path -------------------------------------------------------------


class TestLoadPathIsolation:
    def test_load_path_is_cleared(self, code):
        assert 'os.environ.pop("JULIA_LOAD_PATH", None)' in code

    def test_it_is_cleared_before_the_juliacall_import(self, source):
        """Order is the whole property. Clearing it afterwards does nothing."""
        clear = source.index('os.environ.pop("JULIA_LOAD_PATH", None)')
        first_import = source.index("from juliacall import Main as jl")
        assert clear < first_import, (
            "JULIA_LOAD_PATH must be cleared BEFORE juliacall is imported; "
            "the bootstrap happens during that import"
        )

    def test_the_reason_is_recorded(self, source):
        """This looks removable to anyone who does not know the history."""
        assert "pixi_jll" in source


# --- 2. instantiate only; the manifest stays put ------------------------------


class TestInstallOnlyInstantiates:
    def test_the_stripping_keeps_the_julia_program(self, code):
        """Guard the guard both ways. The Julia program is a string, and it must
        survive; the Julia comments inside it must not, since they name the very
        calls the next test forbids."""
        assert "Pkg.instantiate()" in code and "Pkg.precompile()" in code
        assert "instantiate() ONLY" not in code, "a Julia comment survived"
        assert "atexit handler" not in code, "a Python comment survived"

    def test_it_never_resolves_updates_or_upgrades(self, code):
        for call in ("Pkg.resolve(", "Pkg.update(", "Pkg.up("):
            assert call not in code, (
                f"install_julia.py calls {call}..., which re-checks the manifest "
                "against the live registry. A retroactive compat edit then fails "
                "it, and the fallback is a fresh resolution of the whole stack."
            )

    def test_pkg_add_runs_only_in_the_machine_local_gpu_env(self, code):
        """Pkg.add resolves too; it must never run with env/ active."""
        adds = [m.start() for m in re.finditer(r"Pkg\.add\(", code)]
        assert adds, "no Pkg.add at all: has the GPU install moved? update this test"
        for pos in adds:
            last_activate = code.rfind("Pkg.activate(", 0, pos)
            assert last_activate != -1 and code.startswith(
                'Pkg.activate("{gpu_env_dir}")', last_activate
            ), "Pkg.add runs while env/ (the pinned project) is the active one"


class TestManifestIsNeverTouched:
    @pytest.mark.parametrize(
        "pattern",
        [
            r"os\.remove\(\s*manifest",
            r"os\.unlink\(\s*manifest",
            r"manifest\w*\s*\)\s*\.unlink\(",
            r"shutil\.move\(\s*manifest",
            r"os\.rename\(\s*manifest",
            r"\.before-retry",
            r"Manifest\.toml\.backup",
            r"\batexit\b",
        ],
    )
    def test_no_construct_displaces_it(self, code, pattern):
        assert not re.search(pattern, code), (
            f"install_julia.py matches {pattern!r}. Nothing may move, rename or "
            "delete env/Manifest.toml: a project's pin is that file."
        )

    @pytest.mark.parametrize("fails", [0, 2, 99])
    def test_it_is_byte_identical_after_any_run(self, tmp_path, fails):
        """Success, success after retries, and giving up all leave it alone --
        and leave no backup copy beside it."""
        root = make_tree(tmp_path, NO_JULIA_PIN)
        run_installer(root, fails=fails)
        assert (root / "env" / "Manifest.toml").read_bytes() == MANIFEST
        assert sorted(p.name for p in (root / "env").iterdir()) == [
            "Manifest.toml",
            "juliapkg.json",
            "scripts",
        ]


# --- 3. retries -----------------------------------------------------------------


class TestRetries:
    def test_there_are_ten_attempts(self):
        assert attempts_constant() == 10

    def test_a_clean_install_runs_once(self, tmp_path):
        result, calls, _ = run_installer(make_tree(tmp_path, NO_JULIA_PIN))
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls == 1

    def test_a_rejected_cache_is_cleared_and_the_install_retried(self, tmp_path):
        """Fails twice, poisoning the cache each time; succeeds on attempt 3
        only because the cache was cleared before each retry."""
        root = make_tree(tmp_path, NO_JULIA_PIN)
        result, calls, _ = run_installer(root, fails=2)
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls == 3, f"expected success on the third attempt, got {calls}"
        assert "Removed compiled cache" in result.stdout
        assert "the manifest is kept" in result.stdout

    def test_it_gives_up_after_the_last_attempt_and_fails(self, tmp_path):
        result, calls, _ = run_installer(make_tree(tmp_path, NO_JULIA_PIN), fails=99)
        assert result.returncode != 0, "the install passed although Julia never did"
        assert calls == attempts_constant()
        assert "nothing was re-resolved" in result.stdout


# --- 4. the bundled Julia's version ------------------------------------------


class TestBundledJuliaVersion:
    @pytest.mark.parametrize(
        "juliapkg",
        [NO_JULIA_PIN, {**NO_JULIA_PIN, "julia": "1.10, 1.11, 1.12"}],
        ids=["no-julia-key", "a-range-not-a-pin"],
    )
    def test_without_an_exact_pin_the_bundled_julia_is_used(self, tmp_path, juliapkg):
        """The template's own juliapkg.json has no "julia" key. fire's code read
        json.load(f)["julia"] and raised KeyError on it."""
        root = make_tree(tmp_path, juliapkg)
        exe = add_bundled_julia(root)
        result, _, saw = run_installer(
            root, bundled_version="1.12.4", inherited_exe=str(exe)
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert exe.is_file()
        assert saw == str(exe)

    def test_the_pinned_version_is_kept(self, tmp_path):
        root = make_tree(tmp_path, {**NO_JULIA_PIN, "julia": "=1.12.6"})
        exe = add_bundled_julia(root)
        result, _, saw = run_installer(
            root, bundled_version="1.12.6", inherited_exe=str(exe)
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert exe.is_file() and saw == str(exe)

    def test_another_version_is_removed_so_the_pinned_one_is_installed(self, tmp_path):
        """And PYTHON_JULIAPKG_EXE, which env.sh exported while the old binary
        existed, must not survive -- or juliapkg is pointed at a deleted file."""
        root = make_tree(tmp_path, {**NO_JULIA_PIN, "julia": "=1.12.6"})
        exe = add_bundled_julia(root)
        result, _, saw = run_installer(
            root, bundled_version="1.12.4", inherited_exe=str(exe)
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "removing it so the pinned Julia is installed" in result.stdout
        assert not (root / ".julia" / "pyjuliapkg" / "install").exists()
        assert not (root / ".julia" / "pyjuliapkg" / "meta.json").exists()
        assert not (root / ".julia" / "Manifest.toml").exists()
        assert saw == "", f"juliacall would still have been handed {saw}"
        # .julia/Manifest.toml is juliapkg's; the project's pin is untouched.
        assert (root / "env" / "Manifest.toml").read_bytes() == MANIFEST

    def test_an_inherited_julia_from_another_checkout_is_dropped(self, tmp_path):
        root = make_tree(tmp_path, NO_JULIA_PIN)
        foreign = "/some/other/repo/.julia/pyjuliapkg/install/bin/julia"
        result, _, saw = run_installer(root, inherited_exe=foreign)
        assert result.returncode == 0, result.stdout + result.stderr
        assert saw == ""
        assert "Ignoring inherited PYTHON_JULIAPKG_EXE" in result.stdout


# --- 5. bootstrap repair -------------------------------------------------------


class TestBootstrapRepair:
    def test_the_repair_function_exists(self, source):
        tree = ast.parse(source)
        names = {
            node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
        }
        assert "_retry_after_instantiate" in names

    def test_it_runs_instantiate(self, source):
        assert "Pkg.instantiate(); Pkg.precompile()" in source

    def test_it_retries_the_import_only_once(self, source):
        """A loop here would hide a genuinely broken environment behind delay."""
        assert source.count("from juliacall import Main as jl") == 2

    def test_it_clears_half_initialized_modules_before_retrying(self, source):
        """Without this the retry re-uses the failed import from sys.modules."""
        assert 'in ("juliacall", "juliapkg")' in source

    def test_it_gives_up_when_nothing_was_installed(self, source):
        """If there is no Julia yet, this is a different failure entirely."""
        assert "if not os.path.isfile(julia):" in source


class TestNoStaleCondaClaims:
    def test_does_not_claim_a_conda_environment(self, source):
        """This project has used uv since 2026-05-27."""
        assert "conda environment Python" not in source
