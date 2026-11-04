"""env/Manifest.toml is the pin that decides which Julia package versions run.

Julia, not Python, computes the estimates in the projects this template is for,
so the Julia package set is the one whose drift changes results. The pin can be
lost three ways, each needing its own guard, and each of which once produced a
SUCCESSFUL build:

1. THE MANIFEST IS MISSING. `Pkg.instantiate()` with no Manifest.toml does not
   fail -- it resolves from Project.toml, whose ranges admit any
   FixedEffectModels 1.x, and reports success. julia-instantiate refuses.

2. THE MANIFEST IS REWRITTEN. Pkg rewrites a manifest it cannot install as
   recorded rather than failing (here, 2026-08-16: a committed 1.12.4 manifest
   silently replaced by a 1.11.9 one on a runner). julia-check-pin compares the
   manifest with env/Manifest.toml.sha256 and FAILS the build. Until 2026-11-04
   it asked git and only warned, which let `make environment` succeed over a
   re-resolved stack, and said "pin NOT verified" wherever git was absent -- in
   a replication package shipped as an archive, for one.

3. THE INSTALL FAILS PART-WAY. On macOS 27 the kernel kills Julia processes
   loading freshly compiled package images, and a rejected image stays
   rejected. julia-instantiate retries over a cleared compiled cache, loads every
   dependency inside the loop, and exits non-zero when the attempts run out --
   before 2026-11-04 a failed instantiate fell through to the check, which
   passed.

The pin is opt-in. A template cannot commit a manifest (it pins only for the
Julia it was resolved with, and the achievable Julia depends on the host
Python), so with no hash file the check says it is not enabled and passes; a
project turns it on with `make -C env julia-pin` and commits both files.

These tests run the REAL env/Makefile rules, env.sh and runjulia in a throwaway
tree, with a stand-in julia: they check what make does, not what the recipe text
says, and they never start Julia or download anything.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_MAKEFILE = REPO_ROOT / "env" / "Makefile"
MANIFEST = REPO_ROOT / "env" / "Manifest.toml"
HASH = REPO_ROOT / "env" / "Manifest.toml.sha256"
MAKE = shutil.which("gmake") or shutil.which("make")

# conftest.py skips `julia` tests when env/Project.toml is absent, which is what
# bootstrap.py --python-only produces. needs_env is applied per test below, only
# where a test reads the manifest a real build produced.
pytestmark = [
    pytest.mark.julia,
    pytest.mark.skipif(MAKE is None, reason="no make on PATH"),
]

PINNED = b'julia_version = "1.12.6"\nmanifest_format = "2.0"\n'

# Stand-in for the bundled Julia. runjulia first asks it for a version check
# (answered without counting); every other call is an attempt. It fails the way
# macOS 27 does -- a failed attempt leaves a "rejected" image in the compiled
# cache, and while that file is there every later attempt fails too -- and it
# succeeds once called more than FAKE_FAILS times with a clean cache.
# FAKE_REWRITE makes it rewrite the manifest, as Pkg does on another Julia.
FAKE_JULIA = """#!/bin/bash
case "$*" in *VersionNumber*) printf ok; exit 0;; esac
d="$JULIA_DEPOT_PATH"
n=$(( $(cat "$d/calls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$d/calls"
if [ -n "$FAKE_REWRITE" ]; then echo "# rewritten by Pkg" >> "$JULIA_PROJECT/Manifest.toml"; fi
[ -e "$d/compiled/rejected" ] && exit 1
if [ "$n" -le "${FAKE_FAILS:-0}" ]; then
  mkdir -p "$d/compiled"; touch "$d/compiled/rejected"; exit 1
fi
exit 0
"""


def sha256_line(data: bytes) -> str:
    return f"{hashlib.sha256(data).hexdigest()}  Manifest.toml\n"


def make_tree(
    tmp_path: Path, manifest: bytes | None = PINNED, hash_text: str | None = None
) -> Path:
    """A minimal project: the real env/Makefile, env.sh and runjulia, the
    repro-tools library they include (symlinked), and a stand-in bundled Julia."""
    root = tmp_path / "proj"
    (root / "env" / "scripts").mkdir(parents=True)
    shutil.copy(ENV_MAKEFILE, root / "env" / "Makefile")
    shutil.copy(REPO_ROOT / "env" / "env.sh", root / "env" / "env.sh")
    shutil.copy(REPO_ROOT / "env" / "Project.toml", root / "env" / "Project.toml")
    shutil.copy(
        REPO_ROOT / "env" / "scripts" / "runjulia",
        root / "env" / "scripts" / "runjulia",
    )
    (root / "lib").mkdir()
    (root / "lib" / "repro-tools").symlink_to(REPO_ROOT / "lib" / "repro-tools")
    if manifest is not None:
        (root / "env" / "Manifest.toml").write_bytes(manifest)
    if hash_text is not None:
        (root / "env" / "Manifest.toml.sha256").write_text(hash_text)
    julia = root / ".julia" / "pyjuliapkg" / "install" / "bin" / "julia"
    julia.parent.mkdir(parents=True)
    julia.write_text(FAKE_JULIA)
    julia.chmod(0o755)
    return root


def make(root: Path, *args: str, **fake: str) -> subprocess.CompletedProcess:
    """Run make in the tree's env/, with nothing inherited that could point it
    back at this checkout."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("JULIA", "PYTHON_JULIA", "MAKE", "MFLAGS"))
        and k not in ("REPRO_PROJECT_ROOT", "PYTHONPATH")
    }
    env.update(fake)
    return subprocess.run(
        [MAKE, "--no-print-directory", "-C", str(root / "env"), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def calls(root: Path) -> int:
    path = root / ".julia" / "calls"
    return int(path.read_text()) if path.exists() else 0


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, timeout=60
    )


def attempts() -> int:
    m = re.search(
        r"^JULIA_PRECOMPILE_ATTEMPTS := (\d+)$", ENV_MAKEFILE.read_text(), re.M
    )
    assert m, "JULIA_PRECOMPILE_ATTEMPTS is not defined in env/Makefile"
    return int(m.group(1))


# --- the committed state ------------------------------------------------------


class TestWhatIsCommitted:
    def test_this_template_deliberately_does_not_track_the_manifest(self):
        """A manifest pins only for the Julia it was resolved with, and a
        template cannot control which Julia a machine can install: juliacall
        ties OpenSSL_jll, and through it the maximum Julia, to the host Python.
        Committing one made CI report "NOT REPRODUCING THE PINNED VERSIONS" on
        every run. A PROJECT should commit it; this skips there.
        """
        if (REPO_ROOT / "template-origin.toml").is_file():
            pytest.skip("a generated project: committing the manifest is right here")
        result = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "env/Manifest.toml"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0, (
            "env/Manifest.toml is tracked in the TEMPLATE, reversing a documented "
            "exception; see the constitution's 'Compliance note, 2026-08-16'."
        )

    @pytest.mark.needs_own_git_repo
    def test_manifest_and_hash_are_committed_together_or_not_at_all(self):
        """A committed manifest without its hash fails every fresh clone's
        build, and a hash without its manifest pins nothing. .gitignore ignores
        both by default, so turning the pin on means un-ignoring both."""

        def tracked(path: str) -> bool:
            return (
                subprocess.run(
                    ["git", "ls-files", "--error-unmatch", path],
                    cwd=REPO_ROOT,
                    capture_output=True,
                ).returncode
                == 0
            )

        manifest, digest = (
            tracked("env/Manifest.toml"),
            tracked("env/Manifest.toml.sha256"),
        )
        assert manifest == digest, (
            f"git tracks env/Manifest.toml: {manifest}, "
            f"env/Manifest.toml.sha256: {digest}. Commit both or neither; "
            "`make -C env julia-pin` writes the hash."
        )

    def test_a_recorded_hash_matches_the_manifest(self):
        """Where the pin is on, a relock that forgot the hash, or a hash
        restored without its manifest, would fail every build. Catch it here."""
        if not HASH.is_file():
            pytest.skip("pin check not enabled here (no env/Manifest.toml.sha256)")
        assert MANIFEST.is_file(), "a hash is recorded but the manifest is missing"
        recorded = HASH.read_text().split()[0]
        actual = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
        assert recorded == actual, (
            "env/Manifest.toml.sha256 does not match env/Manifest.toml. Restore "
            "the manifest, or move the pin deliberately with "
            "`make -C env julia-relock`."
        )

    @pytest.mark.needs_env
    def test_a_built_manifest_records_the_julia_it_was_resolved_with(self):
        """julia_version is what makes a later rewrite explicable."""
        if not MANIFEST.is_file():
            pytest.skip("no env/Manifest.toml: the environment has not been built")
        assert "julia_version" in MANIFEST.read_text()


# --- julia-check-pin ------------------------------------------------------------


class TestCheckPin:
    def test_passes_when_the_manifest_is_unchanged(self, tmp_path):
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-check-pin")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "Manifest.toml unchanged" in run.stdout

    def test_fails_when_the_manifest_was_rewritten(self, tmp_path):
        root = make_tree(tmp_path, b"what Pkg wrote instead\n", sha256_line(PINNED))
        run = make(root, "julia-check-pin")
        assert run.returncode != 0, "a rewritten manifest passed the pin check"
        assert "NOT REPRODUCING" in run.stdout

    def test_fails_when_the_pinned_manifest_is_missing(self, tmp_path):
        root = make_tree(tmp_path, None, sha256_line(PINNED))
        run = make(root, "julia-check-pin")
        assert run.returncode != 0
        assert "missing" in run.stdout

    def test_without_a_hash_it_says_it_is_off_and_passes(self, tmp_path):
        """The template's own state. It must SAY the versions were not
        verified: silence would read as a pass."""
        root = make_tree(tmp_path, PINNED, None)
        run = make(root, "julia-check-pin")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "not enabled" in run.stdout and "NOT verified" in run.stdout
        assert "julia-pin" in run.stdout, "it should say how to turn it on"

    def test_a_committed_manifest_without_its_hash_fails(self, tmp_path):
        """A project that committed the manifest but not the hash (which
        .gitignore ignores unless told otherwise): the machine that recorded it
        passes, and every fresh clone would otherwise skip the check."""
        root = make_tree(tmp_path, PINNED, None)
        git(root, "init", "-q")
        git(root, "add", "-f", "env/Manifest.toml")
        run = make(root, "julia-check-pin")
        assert run.returncode != 0, "a committed but unverifiable pin passed"
        assert "julia-pin" in run.stdout


# --- julia-pin and julia-relock --------------------------------------------------


class TestTurningThePinOn:
    def test_julia_pin_records_the_hash_and_the_check_then_enforces_it(self, tmp_path):
        root = make_tree(tmp_path, PINNED, None)
        run = make(root, "julia-pin")
        assert run.returncode == 0, run.stdout + run.stderr
        assert (root / "env" / "Manifest.toml.sha256").read_text() == sha256_line(
            PINNED
        )
        assert make(root, "julia-check-pin").returncode == 0
        (root / "env" / "Manifest.toml").write_bytes(b"rewritten\n")
        assert make(root, "julia-check-pin").returncode != 0

    def test_julia_pin_will_not_move_an_existing_pin(self, tmp_path):
        """Once on, the pin moves only through julia-relock, which says so."""
        old = sha256_line(b"the earlier pin\n")
        root = make_tree(tmp_path, PINNED, old)
        run = make(root, "julia-pin")
        assert run.returncode != 0
        assert (root / "env" / "Manifest.toml.sha256").read_text() == old
        assert "julia-relock" in run.stdout

    def test_julia_pin_needs_a_manifest(self, tmp_path):
        root = make_tree(tmp_path, None, None)
        run = make(root, "julia-pin")
        assert run.returncode != 0
        assert "no env/Manifest.toml to pin" in run.stdout, run.stdout + run.stderr
        assert not (root / "env" / "Manifest.toml.sha256").exists()

    def test_julia_pin_will_not_bless_a_rewritten_committed_manifest(self, tmp_path):
        root = make_tree(tmp_path, PINNED, None)
        git(root, "init", "-q")
        git(root, "add", "-f", "env/Manifest.toml")
        (root / "env" / "Manifest.toml").write_bytes(PINNED + b"# Pkg was here\n")
        run = make(root, "julia-pin")
        assert run.returncode != 0
        assert "differs from the committed one" in run.stdout, run.stdout + run.stderr
        assert not (root / "env" / "Manifest.toml.sha256").exists()

    def test_relock_moves_the_hash_with_the_manifest_where_the_pin_is_on(
        self, tmp_path
    ):
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-relock", FAKE_REWRITE="1")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "MOVED" in run.stdout
        new = (root / "env" / "Manifest.toml").read_bytes()
        assert new != PINNED
        assert (root / "env" / "Manifest.toml.sha256").read_text() == sha256_line(new)

    def test_relock_creates_no_hash_where_the_pin_is_off(self, tmp_path):
        """In the template a hash appearing as a side effect would make every
        fresh clone fail."""
        root = make_tree(tmp_path, PINNED, None)
        run = make(root, "julia-relock", FAKE_REWRITE="1")
        assert run.returncode == 0, run.stdout + run.stderr
        assert not (root / "env" / "Manifest.toml.sha256").exists()

    def test_a_failed_relock_leaves_the_hash_alone(self, tmp_path):
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-relock", FAKE_FAILS="99")
        assert run.returncode != 0
        assert (root / "env" / "Manifest.toml.sha256").read_text() == sha256_line(
            PINNED
        )


# --- julia-instantiate -----------------------------------------------------------


class TestInstantiate:
    def test_it_refuses_without_a_manifest_and_never_starts_julia(self, tmp_path):
        root = make_tree(tmp_path, None, None)
        run = make(root, "julia-instantiate")
        assert run.returncode != 0
        assert "Manifest.toml missing" in run.stdout
        assert calls(root) == 0, "Julia ran, so instantiate could have resolved"

    def test_a_clean_run_instantiates_once_and_checks_the_pin(self, tmp_path):
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-instantiate")
        assert run.returncode == 0, run.stdout + run.stderr
        assert calls(root) == 1
        assert "Manifest.toml unchanged" in run.stdout

    def test_a_rejected_cache_is_cleared_and_instantiate_retried(self, tmp_path):
        """Fails twice, poisoning the cache each time; succeeds on attempt 3
        only because the cache was cleared before each retry."""
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-instantiate", FAKE_FAILS="2")
        assert run.returncode == 0, run.stdout + run.stderr
        assert calls(root) == 3, f"expected success on attempt 3, got {calls(root)}"
        assert "Clearing" in run.stdout
        assert "Manifest.toml unchanged" in run.stdout

    def test_the_retries_give_up_and_fail_the_recipe(self, tmp_path):
        """And never reach the pin check, which would pass on an untouched
        manifest and turn a failed install into a success."""
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-instantiate", FAKE_FAILS="99")
        assert run.returncode != 0, "julia-instantiate passed although Julia never did"
        assert calls(root) == attempts() == 10
        assert "Pkg.instantiate() failed" in run.stdout
        assert "Manifest.toml unchanged" not in run.stdout

    def test_a_manifest_rewritten_by_instantiate_fails_the_build(self, tmp_path):
        """The end-to-end case: Pkg rewrites the manifest and exits 0."""
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "julia-instantiate", FAKE_REWRITE="1")
        assert run.returncode != 0, "a rewritten manifest let the build succeed"
        assert "NOT REPRODUCING" in run.stdout

    def test_in_the_template_state_it_passes_and_says_the_pin_is_off(self, tmp_path):
        root = make_tree(tmp_path, PINNED, None)
        run = make(root, "julia-instantiate")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "not enabled" in run.stdout

    def test_a_dry_run_does_not_run_julia(self, tmp_path):
        """With .ONESHELL, a recipe mentioning $(MAKE) is executed even under
        `make -n` -- and fire's julia-instantiate ended in
        `$(MAKE) julia-check-pin`. Here that would have made `make -n
        environment`, which the tests and CI use to inspect the plan, really
        instantiate the Julia stack."""
        root = make_tree(tmp_path, PINNED, sha256_line(PINNED))
        run = make(root, "-n", "julia-instantiate")
        assert run.returncode == 0, run.stdout + run.stderr
        assert calls(root) == 0, "`make -n julia-instantiate` executed Julia"

    def test_every_dependency_is_loaded_inside_the_retry_loop(self):
        """A package image's first load can be killed on macOS 27, and a killed
        image stays rejected. Loading every dependency inside the retried
        command makes that first load happen where it is retried, not in an
        analysis."""
        text = ENV_MAKEFILE.read_text()
        start = text.index("\njulia-instantiate:")
        recipe = text[start : text.index("\n\n", start + 1)]
        loop = recipe[recipe.index("for attempt in") : recipe.index("done")]
        assert "$(JULIA_WARMUP)" in loop
        assert "Base.require(Main, Symbol(d))" in text
        assert "Pkg.project().dependencies" in text
