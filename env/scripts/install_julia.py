#!/usr/bin/env python3
"""
Trigger Julia installation via juliacall.

This script imports juliacall, which automatically downloads and installs
Julia if not already present. This allows 'make environment' to set up
the complete environment in one command.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys

# Attempts at the Julia package install, each after clearing the compiled cache.
# The comment above the retry loop explains why clearing is what makes a retry
# work. Ported from fire, 2026-11-04.
JULIA_INSTALL_ATTEMPTS = 10

print("=" * 80)
print("Installing Julia via juliacall...")
print("=" * 80)
print()

# Calculate environment directory FIRST (before importing juliacall)
# This script lives in env/scripts/, so go up two levels to the project root.
script_dir = os.path.dirname(os.path.abspath(__file__))  # env/scripts/
repo_root = os.path.dirname(os.path.dirname(script_dir))  # project root
env_dir = os.path.join(repo_root, "env")  # env/
julia_depot = os.path.join(repo_root, ".julia")

# Configure Julia to use project-local depot (not ~/.julia)
os.environ["JULIA_DEPOT_PATH"] = julia_depot

# CRITICAL: PythonCall should NOT be in env/Project.toml!
# It is managed by juliacall in .julia/pyjuliapkg/ and should only exist there.
# Adding it to env/Project.toml causes "Package PythonCall does not seem to be
# installed" errors because Julia looks for it in the wrong project.

# Tell juliacall to create its pyjuliapkg environment inside .julia/
# Juliacall will create .julia/pyjuliapkg/ subdirectory with Project.toml and Manifest.toml
# If not set, juliacall defaults to ~/.julia/pyjuliapkg (global, not project-local)
os.environ["PYTHON_JULIAPKG_PROJECT"] = julia_depot

# Configure PythonCall to use system Python (not CondaPkg)
# This prevents CondaPkg from creating a redundant Python environment
os.environ["JULIA_CONDAPKG_BACKEND"] = "Null"
os.environ["JULIA_PYTHONCALL_EXE"] = sys.executable

# Always drop juliaup from PATH so juliacall can never reuse a global juliaup
# Julia. The project must be self-contained: either the bundled Julia, or a fresh
# Julia that juliacall installs into .julia/pyjuliapkg/.
path_parts = os.environ.get("PATH", "").split(os.pathsep)
filtered = [p for p in path_parts if "juliaup" not in p.lower()]
if filtered != path_parts:
    os.environ["PATH"] = os.pathsep.join(filtered)
    print("Removed juliaup from PATH (project uses repo-local Julia only)")


def _pinned_julia_spec() -> str:
    """The "julia" entry of env/juliapkg.json, or "" when it pins none.

    The template's juliapkg.json deliberately has no "julia" key (an exact Julia
    pin cannot be portable; see env/Makefile above julia-install-via-python), but
    a project that knows its platforms may add one. fire's version of this code
    read json.load(f)["julia"] and so raised KeyError on the template's file.
    """
    try:
        with open(os.path.join(env_dir, "juliapkg.json")) as f:
            spec = json.load(f).get("julia", "")
    except FileNotFoundError:
        return ""
    return spec.strip() if isinstance(spec, str) else ""


# Prefer the bundled Julia in .julia/pyjuliapkg/install/bin/julia -- but, when
# env/juliapkg.json pins an exact Julia ("=1.12.6"), only at that version.
# Ported from fire, 2026-11-04.
#
# A bundled Julia is handed to juliapkg as PYTHON_JULIAPKG_EXE, an override under
# which juliapkg never checks the version. So a depot built under an older pin
# kept its old Julia through every later `make environment`: on 2026-10-26 a fire
# checkout was still running 1.12.4 against a 1.12.6 pin and manifest, and the
# pin check passed, because it compares only the manifest. Any other version is
# removed here so that juliapkg installs the pinned one. With no exact pin (the
# template's own juliapkg.json) there is nothing to compare against, and the
# bundled Julia is used as it is.
bundled_julia = os.path.join(julia_depot, "pyjuliapkg", "install", "bin", "julia")
julia_spec = _pinned_julia_spec()
if os.path.isfile(bundled_julia) and julia_spec.startswith("="):
    pinned = julia_spec.lstrip("=")
    try:
        found = subprocess.run(
            [bundled_julia, "--startup-file=no", "-e", "print(VERSION)"],
            capture_output=True,
            text=True,
        ).stdout.strip()
    except OSError:
        found = ""
    if found != pinned:
        print(
            f"Bundled Julia is {found or 'unusable'}, but env/juliapkg.json pins "
            f"{pinned}; removing it so the pinned Julia is installed."
        )
        shutil.rmtree(os.path.join(julia_depot, "pyjuliapkg", "install"))
        # juliapkg's own record still names the old executable and its
        # resolution. These are files in the juliapkg project under .julia/ --
        # .julia/Manifest.toml is juliapkg's, NOT env/Manifest.toml.
        for stale in ("pyjuliapkg/meta.json", "Manifest.toml"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(julia_depot, stale))

if os.path.isfile(bundled_julia):
    os.environ["PYTHON_JULIAPKG_EXE"] = bundled_julia
    print(f"Using bundled Julia at {bundled_julia}")
else:
    # There is no repo-local Julia (or it was just removed above), so any
    # PYTHON_JULIAPKG_EXE in the environment points at a binary that is not this
    # project's: another checkout's, or the one just deleted, which env.sh
    # exported before this script started. Left in place it wins -- juliapkg
    # uses it and never installs the right Julia here. env.sh already unsets it
    # when there is no bundled Julia; this covers the removal above and any
    # caller that bypassed env.sh.
    stale_exe = os.environ.pop("PYTHON_JULIAPKG_EXE", None)
    if stale_exe and not stale_exe.startswith(repo_root):
        print(f"Ignoring inherited PYTHON_JULIAPKG_EXE outside this repo: {stale_exe}")
    print("No bundled Julia yet; juliacall will install one into .julia/pyjuliapkg/")

# Let juliacall download Julia to project-local location
# This ensures zero prerequisites - no need for system Julia or juliaup!
print("Allowing juliacall to manage Julia installation...")
print("This ensures the project is self-contained with zero prerequisites.")
print()

print(f"Julia depot: {julia_depot}")
print(f"Julia project: {env_dir}")
print(f"Python executable: {sys.executable}")
print("(CondaPkg disabled - Julia will use this project's .venv Python)")
print()

want_cuda = os.environ.get("JULIA_ENABLE_CUDA") == "1"
if want_cuda:
    print("GPU support requested (JULIA_ENABLE_CUDA=1)")
    print(
        "CUDA.jl will be installed into a gitignored, machine-local env (.julia/gpu-env)."
    )
    print(
        "run_did.py auto-detects and uses it at runtime; no other machine is affected."
    )
else:
    print("GPU support not requested (JULIA_ENABLE_CUDA unset/0)")
    print("Julia will use CPU-only backends.")

# Clear JULIA_LOAD_PATH before the juliapkg bootstrap. Ported from fire, where
# this was diagnosed against a real breakage.
#
# env/env.sh exports JULIA_LOAD_PATH="<repo>/env:<repo>/.julia:@stdlib" so both
# projects are visible at run time, and runpython sources it before this script
# runs. But JULIA_LOAD_PATH REPLACES the load path wholesale -- it overrides the
# `--project=<depot>` juliapkg passes when it bootstraps PythonCall, so the
# bootstrap resolves against env/ first.
#
# That is fatal because the two projects are pinned differently on purpose:
# env/Manifest.toml pins a whole tree, while the juliapkg project re-resolves
# against the live registry every time. In fire they agreed until the registry
# moved pixi_jll 0.63.2+0 -> 0.76.2+0 on 2026-08-13, after which a clean clone
# died with "Package pixi_jll is required but does not seem to be installed".
# The package WAS installed, at a version the manifest did not name.
#
# A time bomb rather than a flake: it passes for as long as the registry happens
# to still serve the pinned versions, and then breaks every future clone.
os.environ.pop("JULIA_LOAD_PATH", None)

# env/Manifest.toml is NOT moved aside for the juliacall import, and nothing in
# this script moves, renames or deletes it.
#
# Until 2026-11-04 it was hidden here and restored afterwards (by an atexit
# handler if the build died), because "the manifest references PythonCall, which
# the depot does not have yet". That reason expired when JULIA_LOAD_PATH began
# to be cleared just above (2026-08-18): juliacall starts Julia with
# --project=<the juliapkg project in .julia/>, so with the default load path
# env/ is not consulted during the import at all. What remained was the hazard.
# On macOS 27 the kernel can SIGKILL a process loading a freshly compiled
# package image (see the retry loop below), this import loads PythonCall's, and
# atexit does not run on SIGKILL -- so a killed import would have left the
# project with no Manifest.toml and its pin stranded in Manifest.toml.backup.
# fire never hid its manifest, which does list PythonCall, and fresh builds
# bootstrapped cleanly on macOS 27 and Linux on 2026-10-26.


def _retry_after_instantiate(err):
    """Repair a juliapkg bootstrap that resolved a package it did not install.

    Ported from fire, where this was diagnosed on a clean clone. juliapkg
    bootstraps with one command:

        Pkg.Registry.update(); Pkg.add(...); Pkg.resolve(); Pkg.precompile()

    If the registry moves while that runs, precompile can execute against a
    dependency recorded in the manifest but not yet installed, and the whole
    environment build dies. Seen 2026-08-13, when pixi_jll went 0.63.2+0 ->
    0.76.2+0 between two builds a few hours apart:

        ERROR: Package pixi_jll [4d7b5844-...] is required but does not seem
        to be installed: Run `Pkg.instantiate()` to install all recorded
        dependencies.

    Julia's own message names the fix and Pkg.instantiate() is idempotent, so do
    it here rather than failing and telling someone to re-run `make
    environment`. Returns True if the repair ran cleanly and a retry is worth
    attempting.
    """
    julia = os.path.join(julia_depot, "pyjuliapkg", "install", "bin", "julia")
    if not os.path.isfile(julia):
        # Nothing installed yet, so this is not the failure mode above.
        return False

    print(f"  juliacall import failed: {err}", file=sys.stderr)
    print(
        "  Running Pkg.instantiate() in the juliapkg project and retrying once...",
        file=sys.stderr,
    )

    repair_env = dict(os.environ)
    repair_env["JULIA_DEPOT_PATH"] = julia_depot
    repair_env["JULIA_CONDAPKG_BACKEND"] = "Null"
    result = subprocess.run(
        [
            julia,
            f"--project={julia_depot}",
            "--startup-file=no",
            "-e",
            "import Pkg; Pkg.instantiate(); Pkg.precompile()",
        ],
        env=repair_env,
    )
    if result.returncode != 0:
        print("  Pkg.instantiate() did not succeed; not retrying.", file=sys.stderr)
        return False

    # Drop any half-initialized modules so the retry re-executes the import.
    for mod in [m for m in sys.modules if m.split(".")[0] in ("juliacall", "juliapkg")]:
        del sys.modules[mod]
    return True


# Import juliacall - this triggers Julia auto-install if needed
try:
    try:
        from juliacall import Main as jl
    except Exception as bootstrap_err:
        if not _retry_after_instantiate(bootstrap_err):
            raise
        from juliacall import Main as jl

        print("✓ recovered after Pkg.instantiate()")

    print("✓ juliacall imported successfully")
    print()

    # Check Julia version
    julia_version = jl.seval("VERSION")
    print(f"✓ Julia version: {julia_version}")
    print()

    # Get Julia executable path from juliacall
    try:
        julia_cmd = jl.seval("Base.julia_cmd()")
        # Extract executable from Cmd object
        julia_exe = (
            julia_cmd.exec[0]
            if hasattr(julia_cmd, "exec")
            else str(julia_cmd).split()[0]
        )
    except Exception:
        # Method 2: Use Sys.BINDIR
        julia_exe = jl.seval('joinpath(Sys.BINDIR, "julia")')

    print(f"Julia executable: {julia_exe}")
    print()

    # Install packages using subprocess (more robust, won't segfault Python)
    print("Installing Julia packages from Project.toml...")
    print()

    # Build Julia command
    julia_env = os.environ.copy()

    # CRITICAL: Set JULIA_DEPOT_PATH to use local .julia/ directory
    # Without this, Julia may use ~/.julia or other system depots
    julia_env["JULIA_DEPOT_PATH"] = julia_depot

    # CRITICAL: Unset JULIA_PROJECT so Pkg.activate() in Julia code can work
    # juliacall may have set this to the depot project
    julia_env.pop("JULIA_PROJECT", None)
    # CRITICAL: Also drop JULIA_LOAD_PATH. runpython exports it as
    # "env:.julia:@stdlib" (an explicit list with no `@` token), which would
    # shadow Pkg.activate(): the activated GPU env (.julia/gpu-env) would not be
    # on the load path, so precompiling CUDA there fails with
    # "Missing source file for CUDA". Clearing it lets Julia use its default load
    # path, where `@` resolves to whatever Pkg.activate() selected.
    julia_env.pop("JULIA_LOAD_PATH", None)

    julia_env["JULIA_CONDAPKG_BACKEND"] = "Null"
    julia_env["JULIA_PYTHONCALL_EXE"] = sys.executable

    # Build Julia installation code
    # CRITICAL: Don't use "using Pkg" - it tries to load all project dependencies first!
    # Use "import Pkg" instead which doesn't load dependencies
    julia_code_parts = [
        f"""
        import Pkg

        # Activate the env/ project (not .julia/ or .julia/pyjuliapkg/)
        Pkg.activate("{env_dir}")

        println("Active project: ", Base.active_project())

        # instantiate() ONLY -- never resolve, update or add in this project.
        #
        # resolve() re-checks the manifest against the LIVE registry's compat
        # data, which the registry edits retroactively: in fire, General
        # declared a committed CUDA_Runtime_jll / CUDA_Driver_jll pair
        # incompatible on 2026-08-16, so resolve failed on every fresh build
        # and the retry re-resolved about 75 packages (FixedEffectModels among
        # them) while the build reported success. instantiate() installs
        # exactly what the manifest records without consulting registry compat,
        # and resolves from scratch only when there is no manifest -- so it is
        # correct both for a fresh template clone and for a project's pin.
        #
        # If Pkg cannot install the manifest as recorded (typically one written
        # by a different Julia), it rewrites it rather than failing; the
        # julia-check-pin step in env/Makefile then fails the build in a
        # project that has turned the pin on.
        println("Installing packages from Manifest.toml (or resolving if absent)...")
        Pkg.instantiate()
        """
    ]

    # Install CUDA.jl into a SEPARATE, gitignored environment under the depot
    # (.julia/gpu-env) instead of env/Project.toml. This keeps the committed Julia
    # project portable — no CUDA dependency, so instantiating on a non-GPU machine
    # (e.g. a Mac) never pulls it in — and leaves the working tree clean. At runtime
    # run_did.py layers this env onto JULIA_LOAD_PATH when it exists, so `using CUDA`
    # resolves on a GPU machine and is simply absent everywhere else.
    #
    # Pkg.add resolves against the live registry, which is why fire stopped
    # calling it on its pinned project (2026-10-26). Here it runs only after
    # activating gpu-env, a machine-local environment that nothing pins, and
    # env/ is re-activated before anything else happens.
    gpu_env_dir = os.path.join(julia_depot, "gpu-env")
    if want_cuda:
        julia_code_parts.append(f"""
        println()
        println("Installing CUDA.jl into GPU environment: {gpu_env_dir}")
        Pkg.activate("{gpu_env_dir}")
        Pkg.add("CUDA")
        # Precompiling CUDA immediately after a fresh download can transiently
        # fail ("Missing source file ...") while package artifacts are still
        # settling on disk. Retry a few times — it succeeds once writes finish.
        let precompiled = false
            for attempt in 1:3
                try
                    Pkg.precompile()
                    precompiled = true
                    break
                catch err
                    @warn "CUDA precompile attempt $attempt/3 failed; retrying in 5s" exception=err
                    sleep(5)
                end
            end
            precompiled || error("CUDA.jl failed to precompile after 3 attempts")
        end
        Pkg.activate("{env_dir}")  # switch back to the main env project
        println("  ✓ CUDA.jl installed (this machine only; gitignored)")
        """)

    julia_code_parts.append("""
        println()
        println("Precompiling packages...")
        Pkg.precompile()
    """)

    # Don't verify PythonCall here - it's in a different project (depot vs env)
    # The verification will happen when scripts actually use Julia

    julia_code = "".join(julia_code_parts)

    # Run with --project=env/ to force using env/ project instead of depot
    # This is more reliable than Pkg.activate() which can be overridden by env vars
    cmd = [
        julia_exe,
        f"--project={env_dir}",
        "-e",
        julia_code,
    ]

    def run_julia_install():
        return subprocess.run(cmd, env=julia_env, cwd=env_dir).returncode == 0

    # Each retry clears the compiled cache first, and that is the whole cure.
    # Ported from fire, 2026-11-04.
    #
    # On macOS 27 the kernel intermittently kills a Julia process that loads a
    # package image it has just compiled: "SIGKILL (Code Signature Invalid)",
    # CODESIGNING / Invalid Page, in dyld (the crash reports are in
    # ~/Library/Logs/DiagnosticReports/julia-*.ips). Julia prints no error of its
    # own, so the build reports a random set of packages as failed. Worse, the
    # rejected file stays rejected: in fire on 2026-10-26, retrying over the same
    # cache failed six times in a row on the identical 84 packages, while every
    # retry over a cleared cache was a fresh draw. A serial retry over the same
    # cache failed the same way, so serial precompilation is not the cure
    # either. About 60% of cold attempts on a macOS 27 laptop were killed (10 of
    # 16); ten attempts leave well under a 1% chance of failing. Packages that
    # had loaded once never failed again (20 of 20), so env/Makefile's
    # julia-instantiate, which runs after this, also loads every dependency once
    # inside its own retry loop. Where nothing fails, this loop runs once.
    #
    # Retries never touch env/Manifest.toml.
    #
    # The retry used to delete the manifest (until 2026-08-18), then move it
    # aside and announce that the result was not a reproduction (until
    # 2026-11-04), so that it could resolve afresh. Either way a failed install
    # in a project that commits its manifest rebuilt the Julia stack against
    # whatever the registry offered that day. In fire that turned out on
    # 2026-10-26 to be every fresh build, and the build went on to report
    # success. The install now only instantiates, so a failure that survives
    # these retries is a network, disk or depot problem, and re-resolving cannot
    # be the cure. If it still fails, fail.
    compiled_dir = os.path.join(julia_depot, "compiled")
    for attempt in range(1, JULIA_INSTALL_ATTEMPTS + 1):
        if run_julia_install():
            break
        print()
        print(
            f"✗ Julia package installation failed "
            f"(attempt {attempt} of {JULIA_INSTALL_ATTEMPTS})"
        )
        if attempt == JULIA_INSTALL_ATTEMPTS:
            print("  env/Manifest.toml was left as it is; nothing was re-resolved.")
            print("  Check the errors above (network, disk, depot).")
            sys.exit(1)
        if os.path.isdir(compiled_dir):
            shutil.rmtree(compiled_dir, ignore_errors=True)
            print(f"  Removed compiled cache: {compiled_dir}")
        print("Retrying after clearing the compiled cache (the manifest is kept)...")

    # Clean up stray pyjuliapkg directory
    stray_pyjuliapkg = os.path.join(env_dir, "pyjuliapkg")
    if os.path.isdir(stray_pyjuliapkg):
        try:
            shutil.rmtree(stray_pyjuliapkg)
            print(f"Removed stray pyjuliapkg metadata dir: {stray_pyjuliapkg}")
        except Exception as cleanup_err:
            print(f"⚠ Failed to remove stray pyjuliapkg dir: {cleanup_err}")

    print()
    print("✓ Julia packages installed successfully")
    print()

    print("=" * 80)
    print("Julia environment setup complete!")
    print("=" * 80)
    sys.exit(0)

except Exception as e:
    print(f"✗ Error: {e}", file=sys.stderr)
    print()
    print("Julia installation failed. This may be due to:")
    print("  - Network connectivity issues")
    print("  - Insufficient disk space")
    print("  - Permission issues")
    print()
    print("You can retry by running:")
    print("  make environment")
    print()
    sys.exit(1)

# Note: CUDA.jl is installed into the separate gitignored env (.julia/gpu-env)
# above, so env/Project.toml is never modified and needs no portability fix-up.
