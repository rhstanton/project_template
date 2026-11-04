# Julia/Python Integration

This document explains how Julia and Python environments are integrated in this template.

## Overview

The template supports three modes of Python/Julia interaction:

1. **Pure Python**: Use Python libraries directly
2. **Pure Julia**: Run Julia scripts via `runjulia` wrapper
3. **Python ↔ Julia interop**: Call Julia from Python (or vice versa) via juliacall/PythonCall

## Architecture

> **⚠️ CRITICAL: PythonCall Must NOT Be In env/Project.toml**
>
> This is the #1 most common mistake that causes installation failures!
>
> **DO NOT** add `PythonCall` to your `env/Project.toml` dependencies. PythonCall is
> managed by juliacall in `.julia/pyjuliapkg/` and should ONLY exist there.
>
> **Symptom if you do this wrong:**
> ```
> ERROR: ArgumentError: Package PythonCall [6099a3de-...] is required but
> does not seem to be installed
> ```
>
> **Why this happens:** When PythonCall is in `env/Project.toml`, Julia looks for it
> in the `env/` project but it's actually installed in `.julia/pyjuliapkg/`. This
> creates a mismatch that breaks the installation.
>
> **The two projects:**
> - `.julia/pyjuliapkg/` - juliacall's managed environment (contains PythonCall)
> - `env/` - Your analysis packages (DataFrames, FixedEffectModels, etc.)

### Julia Installation

Julia is **automatically installed** via the `juliacall` Python package:

```bash
make environment
# → Installs uv virtualenv with juliacall
# → juliacall downloads Julia to .julia/pyjuliapkg/install/
# → No manual Julia installation needed
```

**Location**: `.julia/pyjuliapkg/install/bin/julia`

**Version**: Julia 1.10-1.12 (determined by juliacall)

### Environment Variables

Critical variables for Julia/Python bridge:

```bash
# Disable CondaPkg (use main Python environment)
export JULIA_CONDAPKG_BACKEND=Null

# Point PythonCall to the uv virtualenv Python
export JULIA_PYTHONCALL_EXE="$REPO_ROOT/.venv/bin/python"

# Julia project location
export JULIA_PROJECT="$REPO_ROOT/env"

# Julia package depot (local to repo)
export JULIA_DEPOT_PATH="$REPO_ROOT/.julia"

# Add shared juliapkg project to load path
export JULIA_LOAD_PATH="$JULIA_PROJECT:$PYTHON_JULIAPKG_PROJECT:@stdlib"

# Point juliacall to bundled Julia
export PYTHON_JULIAPKG_EXE="$REPO_ROOT/.julia/pyjuliapkg/install/bin/julia"

# Julia packages location for juliacall
export PYTHON_JULIAPKG_PROJECT="$REPO_ROOT/.julia"
```

These are set automatically by:
- `env/scripts/runpython` (for Python scripts)
- `env/scripts/runjulia` (for Julia scripts)

## The CondaPkg Problem

**Problem**: By default, PythonCall.jl uses CondaPkg to create its own isolated conda environment at `env/.CondaPkg/.pixi/`.

This creates redundancy:
- Main Python: `.venv/` (~2GB)
- CondaPkg Python: `env/.CondaPkg/.pixi/` (~500MB)
- Two separate Python installations with duplicate packages

**Solution**: Set `JULIA_CONDAPKG_BACKEND=Null` to disable CondaPkg and use the main Python environment.

**Benefits**:
- ✅ Single Python environment
- ✅ Saves ~500MB disk space
- ✅ Faster installation
- ✅ Consistent packages everywhere
- ✅ Simpler debugging

## Version coupling & gotchas

The Julia/Python bridge has a few non-obvious version constraints. They were hard-won — read this before changing `juliacall`, `PythonCall`, `pandas`, or Julia.

- **`juliacall` (Python) and `PythonCall` (Julia) are lockstep-versioned** — they must match exactly. `juliacall` is pinned in `pyproject.toml` (currently `==0.9.34`); the matching `PythonCall` is installed into the `.julia` depot by juliacall's `juliapkg`. **Never bump one side alone:** change the `juliacall` pin, then re-resolve the depot so both move together (see "Upgrading" below).

- **The Julia version is derived from the Python interpreter's OpenSSL — this is why the project requires Python 3.12.** juliapkg's rule `OpenSSL_jll = "<=python"` pins the Julia-side OpenSSL to ≤ the OpenSSL that Python's `ssl` links against, and Julia ≥1.12 requires OpenSSL ≥3.5. uv's CPython for **Python 3.12 links OpenSSL 3.5 on both macOS and Linux**, so juliapkg installs **Julia 1.12 everywhere** — local builds and the Docker image now run the identical Julia version. (Under the old Python 3.11, macOS CPython linked OpenSSL 3.0, capping macOS at **Julia 1.11** while Linux/Docker got 1.12 — a platform split that bumping to 3.12 removed.) If a fresh `make environment` ever fails with `ERROR: Unsatisfiable requirements detected for package OpenSSL_jll`, this rule is why: let juliapkg install the Julia it wants for that Python; do **not** force a newer bundled Julia than the Python's OpenSSL allows, and do not drop below Python 3.12.

- **`pandas<3` is required** (pinned in `pyproject.toml`). PythonCall 0.9.x cannot convert a pandas-3.0 DataFrame to a Julia DataFrame — `jl.DataFrame(df)` raises `ArgumentError: ... doesn't satisfy the Tables.jl AbstractRow interface` — which breaks `run_did.py`. Lift this only together with a PythonCall version that supports pandas 3.

- **`env/Project.toml` holds only packages that are used.** `Arrow`/`RDatasets` were removed (unused; `Arrow` also had precompile trouble on the Julia version in use at the time). Keep it lean: everything here is installed and precompiled on every environment build.

### Upgrading the Julia stack safely

1. Bump the `juliacall` pin in `pyproject.toml`, then `uv lock && uv sync`.
2. `rm .julia/Manifest.toml` and run `make environment`, so juliapkg re-resolves `PythonCall` to the version matching the installed Julia (a stale Manifest causes an "empty intersection" resolve error). That is juliapkg's own manifest in the depot, **not** `env/Manifest.toml`, which pins the analysis packages and is moved only with `make -C env julia-relock`.
3. `make all` (exercises `run_did.py`'s pandas→Julia conversion) and `make check`.
4. Rebuild the Docker image and confirm it still reproduces the artifacts.

## Pinning the Julia packages

`env/Project.toml` admits ranges (any `FixedEffectModels` 1.x), so the package versions that compute a project's results are fixed only by `env/Manifest.toml`. This section describes how the build treats that file; the history behind each rule is in comments in `env/scripts/install_julia.py` and `env/Makefile`, most of it found first in a downstream project and ported here on November 4, 2026.

### What the build does

- **It instantiates and never resolves.** `install_julia.py` and `make -C env julia-instantiate` call `Pkg.instantiate()`, which installs exactly what the manifest records without consulting the registry, and resolves only when there is no manifest (a fresh clone of the template). Nothing calls `Pkg.resolve()`, `Pkg.update()` or `Pkg.add()` on `env/`: those re-check the manifest against the live registry, which can be edited retroactively, and in the downstream project a single such edit made every fresh build re-resolve about 75 packages while reporting success. The one `Pkg.add` is for CUDA.jl, into the machine-local `.julia/gpu-env`, which nothing pins.
- **It never moves, renames or deletes `env/Manifest.toml`.** Earlier versions hid it during the juliacall import, and on a failed install deleted it or moved it aside to re-resolve. Each of those could lose a project's pin.
- **A failed install is retried up to ten times, each after deleting `.julia/compiled`.** On macOS 27 the kernel intermittently kills a Julia process that loads a package image it has just compiled, and a rejected image stays rejected until the cache is cleared; about 60% of cold attempts were killed in testing, and ten attempts leave under a 1% chance of failing. `julia-instantiate` also loads every dependency once inside its retry loop, so no image meets its first load in an analysis. Where nothing fails, each step runs once. A failure that survives the retries stops the build; nothing is re-resolved.
- **If `env/juliapkg.json` pins an exact Julia** (`"julia": "=1.12.6"`), a bundled Julia of any other version is removed so that juliapkg installs the pinned one; juliapkg itself does not check the version of a Julia it has already installed. The template's `juliapkg.json` has no `"julia"` key (an exact pin cannot be portable; see the comment above `julia-install-via-python` in `env/Makefile`), and then the bundled Julia is used as it is.

### The pin check

`make -C env julia-check-pin` runs at the end of `julia-instantiate`, and so of `make environment`. It compares `env/Manifest.toml` with the hash in `env/Manifest.toml.sha256`, because Pkg rewrites a manifest it cannot install as recorded instead of failing, so after a build the manifest's own contents prove nothing. It works without git, as a replication package shipped as an archive must.

| State | Result |
|---|---|
| No `env/Manifest.toml.sha256`, manifest not committed (the template) | Prints that the pin is not enabled and versions were not verified; passes |
| No `env/Manifest.toml.sha256`, manifest committed | **Fails**: a pin nothing can verify |
| `env/Manifest.toml.sha256` present, manifest matches | Passes: the pinned versions were installed |
| `env/Manifest.toml.sha256` present, manifest changed or missing | **Fails**: `NOT REPRODUCING THE PINNED JULIA PACKAGES` |

The template commits neither file: a manifest pins packages only for the Julia it was resolved with, and which Julia a machine can install depends on its Python's OpenSSL (see "Version coupling & gotchas" above). A project, which knows its platforms, should turn the check on:

1. Run `make environment` on the machines the project must build on.
2. Record the hash. This refuses if a hash already exists, or if a committed manifest has been modified by the build:

   ```bash
   make -C env julia-pin
   ```

3. In `.gitignore`, delete the `/env/Manifest.toml` line and add `!/env/Manifest.toml.sha256`.
4. Commit `env/Manifest.toml` and `env/Manifest.toml.sha256` together.

From then on the pin moves only deliberately, with `make -C env julia-relock`, which runs `Pkg.update()`, rewrites the hash to match and says the pin has moved. Re-run the acceptance test (`make check-baseline`) before trusting results built with a moved pin. If the check fails after a build, restore the manifest with `git checkout env/Manifest.toml` and run `make -C env julia-instantiate` again; a failure that persists usually means this machine runs a different Julia than the manifest was resolved with.

## Usage Patterns

### 1. Pure Python

Standard Python scripts:

```bash
env/scripts/runpython my_script.py
```

Or activate the virtualenv directly (the `env/scripts/run*` wrappers are preferred):
```bash
source .venv/bin/activate
python my_script.py
```

### 2. Pure Julia

Julia scripts using the bundled Julia:

```bash
env/scripts/runjulia my_script.jl
```

Example (`env/examples/sample_julia.jl`):
```julia
using DataFrames

# Create sample data
df = DataFrame(
    x = 1:10,
    y = rand(10)
)

println(df)
println("Mean of y: ", mean(df.y))
```

### 3. Python → Julia (via juliacall)

Call Julia code from Python:

```python
from juliacall import Main as jl

# Load Julia packages
jl.seval("using DataFrames")

# Create Julia DataFrame
df = jl.DataFrame(x=[1,2,3], y=[4,5,6])

# Call Julia functions
mean_y = jl.mean(df.y)
```

Example script: `env/examples/sample_juliacall.py`

### 4. Julia → Python (via PythonCall)

Call Python code from Julia:

```julia
using PythonCall

# Import Python modules
pd = pyimport("pandas")
np = pyimport("numpy")

# Use Python libraries
arr = np.array([1, 2, 3])
df = pd.DataFrame(Dict("x" => [1,2,3], "y" => [4,5,6]))
```

## Package Management

### Python Packages

Managed via `pyproject.toml` (exact versions pinned in `uv.lock`):

```toml
[project]
requires-python = ">=3.12"
dependencies = [
    "pandas",
    "matplotlib",
    "pyyaml",
    "jinja2",
    "juliacall>=0.9.14",
]
```

Install/update:
```bash
uv sync        # or: make environment
```

### Julia Packages

Managed via `env/Project.toml`:

```toml
[deps]
PythonCall = "6099a3de-0909-46bc-b1f4-468b9a2dfc0d"
DataFrames = "a93c6f00-e57d-5684-b7b6-d8193f3e46c0"

[compat]
julia = "1.10, 1.11, 1.12"
PythonCall = "0.9"
DataFrames = "1"
```

**Important**: Do NOT include `name`, `uuid`, `version` fields - this is an environment, not a package.

Install/update:
```bash
make -C env julia-install-via-python
```

## Directory Structure

```
.julia/
├── pyjuliapkg/           # Julia installed by juliacall
│   └── install/
│       └── bin/julia     # Julia binary
├── packages/             # Installed packages
├── compiled/             # Precompiled cache
└── environments/         # Environment-specific data
```

**Git status**: Entire `.julia/` is in `.gitignore`

## Troubleshooting

### "No module named 'juliacall'"

Julia not installed yet:
```bash
make -C env python-env    # Install juliacall
```

### "CondaPkg is trying to install packages"

CondaPkg not disabled:
```bash
# Check environment variables
env | grep JULIA_CONDAPKG_BACKEND
# Should be: JULIA_CONDAPKG_BACKEND=Null

# If using scripts directly (not via make):
export JULIA_CONDAPKG_BACKEND=Null
```

### "LoadError: ArgumentError: Package PythonCall not found"

Julia packages not installed:
```bash
make -C env julia-install-via-python
```

### Julia precompilation fails

The build already retries up to ten times over a cleared compiled cache (see "Pinning the Julia packages"). If it still fails, clear the cache and run it again:
```bash
rm -rf .julia/compiled
make -C env julia-install-via-python julia-instantiate
```

Do not delete `env/Manifest.toml` to get past a failure. In the template it would only be re-resolved, but in a project that commits it, it is the pin: deleting it makes `julia-instantiate` refuse, and a manifest regenerated in its place fails the pin check.

### "Project.toml is for a package, not an environment"

The `env/Project.toml` should NOT have these fields:
```toml
# BAD - remove these:
name = "..."
uuid = "..."
version = "..."
```

Only keep `[deps]` and `[compat]` sections.

## Environment Wrappers

### runpython

Sets up Julia bridge before running Python:

```bash
#!/usr/bin/env bash
# Find repo root
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
PYTHON_BIN="$REPO_ROOT/.venv/bin/python"

# Julia/Python bridge configuration
export PYTHON_JULIACALL_HANDLE_SIGNALS=yes
export PYTHON_JULIAPKG_PROJECT="$REPO_ROOT/.julia"
export JULIA_PROJECT="$REPO_ROOT/env"
export JULIA_DEPOT_PATH="$REPO_ROOT/.julia"
export JULIA_CONDAPKG_BACKEND=Null
export JULIA_PYTHONCALL_EXE="$PYTHON_BIN"

# Add repo root to PYTHONPATH
export PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}"

exec "$PYTHON_BIN" -u "$@"
```

**Key configuration details**:

- `PYTHON_JULIACALL_HANDLE_SIGNALS=yes`: **Prevents segfaults** by letting Python handle system signals instead of Julia. Without this, Julia and Python can conflict over signal handling (SIGINT, SIGTERM, etc.), causing crashes.
- `PYTHON_JULIAPKG_PROJECT`: Points to `.julia/` where juliacall creates the `pyjuliapkg/` subdirectory
- `JULIA_PROJECT`: Points to `env/` for user packages (DataFrames, etc.)
- `JULIA_DEPOT_PATH`: Local package depot (not `~/.julia/`)
- `JULIA_CONDAPKG_BACKEND=Null`: Disables CondaPkg to avoid duplicate Python environments
- `JULIA_PYTHONCALL_EXE`: Points to the uv virtualenv Python so PythonCall uses correct interpreter

### runjulia

Points to bundled Julia and sets project:

```bash
#!/usr/bin/env bash
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BUNDLED_JULIA="$REPO_ROOT/.julia/pyjuliapkg/install/bin/julia"

if [[ ! -x "$BUNDLED_JULIA" ]]; then
  echo "❌ Julia not found. Run: make environment"
  exit 1
fi

export JULIA_PROJECT="$REPO_ROOT/env"
export JULIA_DEPOT_PATH="$REPO_ROOT/.julia"

exec "$BUNDLED_JULIA" --project="$JULIA_PROJECT" "$@"
```

## Best Practices

1. **Always use wrappers**: `env/scripts/runpython` or `env/scripts/runjulia`, not bare `python` or `julia`
2. **Keep environments separate**: Don't install Julia packages via juliacall in scripts (use `env/Project.toml`)
3. **Disable CondaPkg**: Always set `JULIA_CONDAPKG_BACKEND=Null`
4. **Local depot**: Keep `.julia/` in repo root, not global `~/.julia/`
5. **Version control**: Commit `env/Project.toml`. The template does not commit `env/Manifest.toml`, because it cannot control which Julia a machine installs; a project should commit it with `env/Manifest.toml.sha256` (see "Pinning the Julia packages")

## Performance Considerations

### First Call Overhead

The first juliacall import in a Python session takes ~5-10 seconds:
- Loading Julia runtime
- Precompiling packages
- Initializing bridge

Subsequent calls are fast (~milliseconds).

**Mitigation**: Use juliacall for computationally intensive tasks where startup overhead is amortized.

### Data Transfer

Converting between Python and Julia objects has overhead:
- Small arrays (<1000 elements): negligible
- Large arrays (>1M elements): can be significant
- DataFrames: moderate overhead

**Mitigation**:
- Do bulk operations in one language
- Minimize back-and-forth conversions
- Consider pure Julia for large-scale numerical work

## Advanced: GPU Support

The template is configured for CPU-only operation. To add Julia GPU support on a
Linux machine with an NVIDIA card:

1. **Install with CUDA enabled:**
   ```bash
   make environment JULIA_ENABLE_CUDA=1
   ```
   CUDA.jl goes into `.julia/gpu-env`, a gitignored environment on that machine
   only, and `env/env.sh` adds it to `JULIA_LOAD_PATH` when it exists. Do **not**
   add CUDA to `env/Project.toml`: the committed project must instantiate on
   machines without a GPU, and a test enforces this.

2. **Check that Julia sees the card:**
   ```bash
   env/scripts/runjulia -e 'using CUDA; CUDA.versioninfo()'
   ```

3. **Ask FixedEffectModels for double precision.** On the GPU it demeans in
   single precision unless told otherwise (`double_precision` defaults to
   `method == :cpu`), and in single precision a tight tolerance can report
   convergence at a wrong answer. Pass `method = :CUDA, double_precision = true,
   tol = 1e-8`, and compare a GPU run with a CPU run of the same commit before
   trusting either.

4. **CUDA-enabled Python packages** (optional) are ordinary dependencies that
   uv locks like any other:
   ```toml
   # pyproject.toml
   dependencies = [
       "jax[cuda13]",
   ]
   ```

**Note**: GPU support not included by default to keep template simple and portable.

## References

- [juliacall documentation](https://juliapy.github.io/PythonCall.jl/stable/)
- [PythonCall.jl documentation](https://juliapy.github.io/PythonCall.jl/stable/)
- [CondaPkg.jl](https://github.com/JuliaPy/CondaPkg.jl)
- [Julia environment variables](https://docs.julialang.org/en/v1/manual/environment-variables/)
