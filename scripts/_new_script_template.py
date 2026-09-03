#!/usr/bin/env python
"""_new_script_template.py - Starting point for a new analysis script.

Copy this file, rename it, and replace the docstring, the CONFIGURATION block
and the body of `run()`. Do NOT edit it in place: `make lint` and `make
type-check` cover it, so keeping it working keeps the pattern honest.

    cp scripts/_new_script_template.py build_price_trends.py
    env/scripts/runpython build_price_trends.py --help

WHY A TEMPLATE AT ALL. The four things below are easy to leave out and
annoying to retrofit: `setup_environment()` (so the script survives being run
from a Jupyter/IPython/Emacs buffer as well as the shell), `friendly_docopt`
(so a mistyped flag suggests the right one instead of dumping usage),
`print_config` (so the run's actual parameters are in the log next to its
output), and `auto_build_record` (so every artifact carries provenance -
inputs, outputs, git state, command line). The last one is the one that
matters six months later.

WHY DOCOPT AND NOT ARGPARSE. The usage text below IS the parser, so `--help`
cannot drift away from what the script accepts. Note that this only works
inside the project environment - docopt is a dependency in pyproject.toml, so
run through `env/scripts/runpython`, never a bare `python3`.

SEPARATE FETCHING FROM ANALYSIS. If this script needs remote data, it is two
scripts: one that downloads into `data/` and records provenance, and this one,
which reads `data/` and never touches the network. Re-running the analysis must
not depend on a remote service being up.

Usage:
  _new_script_template.py [options]
  _new_script_template.py -h | --help
  _new_script_template.py --version

Options:
  -h --help            Show this help message
  --version            Show version information
  --data=<path>        Input data file [default: data/analysis.csv]
  --figure=<path>      Figure output path [default: output/figures/example.pdf]
  --table=<path>       Table output path [default: output/tables/example.tex]
  --dry-run            Report what would be written, write nothing

"""

from __future__ import annotations

import sys
from pathlib import Path

from repro_tools import (
    auto_build_record,
    friendly_docopt,
    print_config,
    setup_environment,
)

from _version import __version__

# The artifact name provenance is filed under. Defaults to this file's stem;
# override if the script builds something whose name differs from the file.
ARTIFACT = Path(__file__).stem


def run(data_file: Path, out_fig: Path, out_table: Path) -> None:
    """Do the actual work: read `data_file`, write `out_fig` and `out_table`.

    Read every number that ends up in a label, annotation or caption OUT of the
    data. Nothing quoted in the output should be typed in by hand, or it goes
    stale the first time the data is refreshed.
    """
    raise NotImplementedError("Replace run() with the real analysis.")


def main() -> None:
    # Detects jupyter / ipython / emacs / terminal and strips IPython's own
    # argv flags, which would otherwise confuse docopt.
    setup_environment()

    args = friendly_docopt(__doc__, version=f"{ARTIFACT} {__version__}")

    data_file = Path(args["--data"])
    out_fig = Path(args["--figure"])
    out_table = Path(args["--table"])
    dry_run = bool(args["--dry-run"])

    print_config(
        {
            "Data": str(data_file),
            "Figure output": str(out_fig),
            "Table output": str(out_table),
            "Dry run": dry_run,
        },
        title=f"RUNNING: {ARTIFACT.upper()}",
    )

    if not data_file.exists():
        print(f"\n❌ Error: input data not found: {data_file}")
        print("   Fetch it first (see the fetch/analysis split in the docstring).\n")
        sys.exit(1)

    if dry_run:
        print(f"Would write {out_fig} and {out_table}; stopping (--dry-run).")
        return

    out_fig.parent.mkdir(parents=True, exist_ok=True)
    out_table.parent.mkdir(parents=True, exist_ok=True)

    run(data_file, out_fig, out_table)

    # Provenance: what went in, what came out, which commit, which command.
    prov_file = out_fig.parent.parent / "provenance" / f"{ARTIFACT}.yml"
    prov_file.parent.mkdir(parents=True, exist_ok=True)
    auto_build_record(
        artifact_name=ARTIFACT,
        out_meta=prov_file,
        inputs=[data_file],
        outputs=[out_fig, out_table],
    )

    print(f"✓ {ARTIFACT} complete")


if __name__ == "__main__":
    main()
