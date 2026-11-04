# ==============================================================================
# Reproducible Research Template - Makefile
# ==============================================================================
#
# This Makefile orchestrates all research analyses and artifact generation.
#
# QUICK START:
#   make environment      # Setup environment (first time only)
#   make all              # Run all analyses
#   make price_base       # Run single analysis
#   make publish          # Publish results to paper/
#   make help             # Show all commands
#
# ==============================================================================
# Configuration: See config.py for centralized paths and analysis definitions
# ==============================================================================

# Delete partial outputs on error
.DELETE_ON_ERROR:

# Default shell with safer options
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

# Check Make version (grouped targets require 4.3+)
MAKE_VERSION := $(shell echo $(MAKE_VERSION) | cut -d. -f1,2)
MAKE_MAJOR := $(shell echo $(MAKE_VERSION) | cut -d. -f1)
MAKE_MINOR := $(shell echo $(MAKE_VERSION) | cut -d. -f2)

# Error if Make < 4.3 (common on macOS which ships 3.81)
ifeq ($(shell test $(MAKE_MAJOR) -lt 4 -o \( $(MAKE_MAJOR) -eq 4 -a $(MAKE_MINOR) -lt 3 \); echo $$?),0)
  $(error \
    \
    ======================================================================== \
    ERROR: GNU Make $(MAKE_VERSION) detected - version 4.3+ required! \
    ======================================================================== \
    This Makefile uses grouped targets (&:) which require Make 4.3+. \
    \
    On macOS: \
      brew install make \
      gmake environment  # Use gmake instead of make \
    \
    On Linux: \
      sudo apt-get install make  # Most distros already have 4.3+ \
    \
    Current make: $(MAKE) \
    ======================================================================== \
  )
endif

# Ensure the repro-tools submodule is checked out. The `include` further down
# (and most targets) depend on it, so this must succeed before parsing continues.
# If it's missing, try to fetch it automatically; if that still fails (e.g. the
# repo was cloned without --recursive and you're offline), stop with a clear
# message instead of a cryptic include failure or `import repro_tools` error.
REPRO_TOOLS_MK := lib/repro-tools/src/repro_tools/lib/common.mk
ifeq ($(wildcard $(REPRO_TOOLS_MK)),)
  $(info Initializing git submodule lib/repro-tools ...)
  $(shell git submodule update --init --recursive >/dev/null 2>&1)
endif
# The advice must differ by audience, because the two cannot act on each other's.
#
# In a git checkout the fix is to fetch the submodule. In a REPLICATION PACKAGE
# there is no submodule and no remote -- `make journal-package` vendors these
# files as ordinary directories and deletes .gitmodules -- so "git clone
# --recursive" is an instruction the recipient cannot follow, and this is a hard
# error, so it would be the last thing they ever saw. .gitmodules is the
# discriminator, precisely because packaging removes it.
ifeq ($(wildcard $(REPRO_TOOLS_MK)),)
ifeq ($(wildcard .gitmodules),)
  $(error \
    \
    ======================================================================== \
    ERROR: the shared machinery is missing from lib/repro-tools/. \
    ======================================================================== \
    This replication package should ship those files vendored, as ordinary \
    directories -- there is nothing for you to fetch. The package was built \
    incorrectly; please report it to the authors. \
    ======================================================================== \
  )
else
  $(error \
    \
    ======================================================================== \
    ERROR: the repro-tools submodule is not checked out (lib/repro-tools/ is empty). \
    ======================================================================== \
    This project depends on the repro-tools submodule. Fetch it with: \
    \
      git submodule update --init --recursive \
    \
    Next time, clone with submodules in one step: \
    \
      git clone --recursive <url> \
    ======================================================================== \
  )
endif
endif

# ==============================================================================
# Environment Variables
# ==============================================================================

# Julia threading (auto-detect CPU cores, or set explicitly)
export JULIA_NUM_THREADS ?= $(shell nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 1)

# ==============================================================================
# Command-Line Overrides
# ==============================================================================
# EXTRA_ARGS: Global arguments appended to all analysis commands
# <analysis>_EXTRA_ARGS: Analysis-specific arguments
#
# Examples:
#   make price_base EXTRA_ARGS="--ylabel='Custom Label'"
#   make remodel_base EXTRA_ARGS="--table-agg=sum"
#   make price_base price_base_EXTRA_ARGS="--title='My Title'"
#
# Priority (lowest to highest):
#   1. Docopt defaults in run_analysis.py
#   2. config.DEFAULTS in shared/config.py
#   3. config.STUDIES[study] in shared/config.py
#   4. EXTRA_ARGS (global, affects all analyses)
#   5. <analysis>_EXTRA_ARGS (analysis-specific, highest priority)

EXTRA_ARGS ?=

# ==============================================================================
# Executable Scripts
# ==============================================================================

# Environment script paths
PYTHON := env/scripts/runpython
JULIA  := env/scripts/runjulia
STATA  := env/scripts/runstata
NOTEBOOK := env/scripts/runnotebook

# repro-tools CLI commands (via Python module for portability)
REPRO_CHECK   := $(PYTHON) -m repro_tools.cli check
REPRO_PUBLISH := $(PYTHON) -m repro_tools.cli publish
REPRO_COMPARE := $(PYTHON) -m repro_tools.cli compare
REPRO_SYSINFO := $(PYTHON) -m repro_tools.cli sysinfo
REPRO_REPORT  := $(PYTHON) -m repro_tools.cli report

# ==============================================================================
# Analysis Definitions
# ==============================================================================
# Each analysis is a "run" that may generate multiple artifacts.
# Think of price_base as an analysis/run, not a single artifact.

# All analyses to run
ANALYSES := price_base remodel_base correlation julia_demo did_example

# Input data files
DATA := data/housing_panel.csv

# ==============================================================================
# Directory Paths
# ==============================================================================

# Repository root (for common.mk)
REPO_ROOT := $(shell pwd)

# Output directories
OUT_FIG_DIR := output/figures
OUT_TBL_DIR := output/tables
OUT_PROV_DIR := output/provenance
OUT_LOG_DIR := output/logs
OUT_EXEC_NB_DIR := output/executed_notebooks

# Paper directories
PAPER_DIR := paper
PAPER_FIG_DIR := $(PAPER_DIR)/figures
PAPER_TBL_DIR := $(PAPER_DIR)/tables

# Default target
.DEFAULT_GOAL := default

# ==============================================================================
# Pre-flight Checks (Run before environment installation)
# ==============================================================================

.PHONY: check-prereq
check-prereq:
	@./scripts/check_prerequisites.sh

# Set up (or repair) the private maintainer overlay: a separate, gitignored
# git repo under private/ for files that must never ship publicly (working
# notes, private agent instructions, per-user tool config). Idempotent.
# See TEMPLATE_USAGE.md → "Keeping private maintainer files".
.PHONY: private-init
private-init:
	@./scripts/init-private.sh

# bump-version lives in lib/repro-tools/src/repro_tools/lib/tools.mk, which is
# included below. A local copy stood here until 2026-08-21 and was dead: tools.mk
# is included after this point, so make used ITS recipe and printed
# "warning: overriding recipe for target 'bump-version'" on every invocation --
# including at the top of `make help`. The shadowed local scripts/bump_version.py
# went with it; it was the pre-split original, missing the shared copy's refusal
# to bump to a version that is not ahead of every existing release tag.
#
# Usage is unchanged: make bump-version VERSION=2.1.0
# Override BUMP_SCRIPT before the include if a project keeps its own.

# Materialize a disposable, bootstrapped instantiation of this template into a
# sibling directory, so a bug reported against "a project made from the template"
# can be reproduced against a real one. This repo already exercises the full
# three-language variant on every build; what it never exercises is bootstrap.py,
# the pruning step every real project starts with.
#
# Disposable on purpose: regenerate rather than maintain. A hand-kept example
# rots, and debugging against a rotted example is worse than having none, because
# you trust the answer.
#
#   make instance                           # full variant, from HEAD
#   make instance VARIANT=python-only
#   make instance VARIANT=no-julia DIRTY=1  # from the working tree instead
#   make instance VARIANT=full BUILD=1      # also build its environment
# Override the location with DEST=/path (must be outside this repo).
INSTANCE_VARIANT := $(if $(VARIANT),$(VARIANT),full)
INSTANCE_DIR := $(abspath $(CURDIR)/..)/project_template-instances

.PHONY: instance
instance:
	@./scripts/make_instance.sh \
		--variant "$(INSTANCE_VARIANT)" \
		$(if $(DEST),--dest "$(DEST)") \
		$(if $(DIRTY),--dirty) \
		$(if $(BUILD),--build) \
		$(if $(FORCE),--force)

# Run the test suite against every bootstrapped variant, locally.
#
# This is the gap that let the same class of failure reach CI three times in one
# day. `make test` here exercises the FULL three-language tree, which no real
# project is; the pruned variants were only ever built by the Bootstrap variants
# workflow, so a test whose premise silently depended on being the template
# passed locally and failed on push.
#
# Deliberately does NOT build each variant's environment. That is what makes it
# fast enough to run before pushing (~1 min against ~10 per variant in CI), and
# it still catches everything that bit us: doc pruning, documented commands,
# Makefile parsing, and tests that assume template-only files exist. CI still
# does the full build; this is the check you can afford to run every time.
#
# Uses THIS repo's interpreter against the variant's tree, since the variant has
# no .venv of its own.
VARIANTS ?= python-only no-julia no-stata
.PHONY: test-variants
test-variants:
	@set -e; \
	failed=""; \
	for v in $(VARIANTS); do \
	  dest="$(INSTANCE_DIR)/test-$$v"; \
	  echo ""; \
	  echo "=== variant: $$v ==="; \
	  rm -rf "$$dest"; \
	  ./scripts/make_instance.sh --variant "$$v" --dest "$$dest" --dirty --force >/dev/null 2>&1 \
	    || { echo "  ✗ could not create the $$v instance"; failed="$$failed $$v"; continue; }; \
	  (CDPATH= cd -- "$$dest" && $(MAKE) -n all >/dev/null 2>&1) \
	    || { echo "  ✗ $$v: 'make all' does not parse"; failed="$$failed $$v"; continue; }; \
	  (CDPATH= cd -- "$$dest" && "$(CURDIR)/.venv/bin/python" -m pytest -q -m "not slow" -p no:cacheprovider) \
	    || { echo "  ✗ $$v: tests failed"; failed="$$failed $$v"; continue; }; \
	  echo "  ✓ $$v"; \
	done; \
	echo ""; \
	if [ -n "$$failed" ]; then \
	  echo "FAILED variants:$$failed"; \
	  exit 1; \
	fi; \
	echo "✓ every variant passes"

.PHONY: instance-list
instance-list:
	@if [ -d "$(INSTANCE_DIR)" ]; then \
		echo "Instances under $(INSTANCE_DIR):"; \
		du -sh "$(INSTANCE_DIR)"/* 2>/dev/null || echo "  (none)"; \
	else \
		echo "No instances yet. Create one with: make instance VARIANT=python-only"; \
	fi

# Removes every generated instance, including any environment built inside one.
# Only ever touches $(INSTANCE_DIR); an instance placed elsewhere with DEST= is
# yours to remove.
.PHONY: instance-clean
instance-clean:
	@if [ -d "$(INSTANCE_DIR)" ]; then \
		echo "Removing $(INSTANCE_DIR)"; \
		rm -rf "$(INSTANCE_DIR)"; \
	else \
		echo "Nothing to remove."; \
	fi

# ==============================================================================
# Include Generic Targets from repro-tools
# ==============================================================================
# This provides common targets used across all research projects:
#   - environment, examples, sample-*
#   - clean, cleanall, verify, test, test-cov
#   - lint, format, type-check, check
#   - update-submodules, update-environment
#   - diff-outputs, pre-submit, replication-report
#   - init-submodules (automatically run)

include lib/repro-tools/src/repro_tools/lib/common.mk

# ==============================================================================
# Main Build Targets
# ==============================================================================

# All targets
.PHONY: all
all:
	@rm -f .make_build_marker
	@$(MAKE) --no-print-directory $(ANALYSES)
	@if [ -f .make_build_marker ]; then \
		echo ""; \
		echo "=========================================="; \
		echo "✓ All analyses complete!"; \
		echo "=========================================="; \
		echo ""; \
		echo "Results:"; \
		echo "  - Figures: output/figures/"; \
		echo "  - Tables:  output/tables/"; \
		echo "  - Provenance: output/provenance/"; \
		echo ""; \
		rm -f .make_build_marker; \
	else \
		echo ""; \
		echo "=========================================="; \
		echo "✓ Nothing to do - all outputs up-to-date"; \
		echo "=========================================="; \
		echo ""; \
		echo "All artifacts are already built:"; \
		echo "  - Figures: output/figures/"; \
		echo "  - Tables:  output/tables/"; \
		echo "  - Provenance: output/provenance/"; \
		echo ""; \
		echo "To force rebuild: make clean && make all"; \
		echo ""; \
	fi

# ==============================================================================
# Analysis Build Rules (Macro-Based System)
# ==============================================================================
# Flexible analysis definitions - no rigid naming conventions required.
# Each analysis explicitly defines its script, inputs, and outputs.
# - Can have different numbers or types of outputs per analysis
# - Easier to add analyses with non-standard configurations
#
# Inspired by housing-analysis/Makefile but simplified for template use.
# ==============================================================================

# ------------------------------------------------------------------------------
# Analysis Definitions
# ------------------------------------------------------------------------------
# Define configuration for each analysis using simple Make variables.
# Format:
#   <analysis>.script  = path to script (.py or .ipynb)
#   <analysis>.runner  = command to run it (auto-detected if not specified)
#   <analysis>.inputs  = input files
#   <analysis>.outputs = output files (space-separated)
#   <analysis>.args    = command-line arguments
#
# NOTE: If both .py and .ipynb exist, .ipynb takes priority (assumed .py was
#       generated from .ipynb). Set .runner explicitly to override.

# price_base analysis
price_base.script  := run_analysis.py
price_base.runner  := $(PYTHON)
price_base.inputs  := $(DATA)
price_base.outputs := $(OUT_FIG_DIR)/price_base.pdf $(OUT_TBL_DIR)/price_base.tex $(OUT_PROV_DIR)/price_base.yml
price_base.args    := price_base

# remodel_base analysis
remodel_base.script  := run_analysis.py
remodel_base.runner  := $(PYTHON)
remodel_base.inputs  := $(DATA)
remodel_base.outputs := $(OUT_FIG_DIR)/remodel_base.pdf $(OUT_TBL_DIR)/remodel_base.tex $(OUT_PROV_DIR)/remodel_base.yml
remodel_base.args    := remodel_base

# correlation analysis (Jupyter notebook example)
correlation.script  := notebooks/correlation_analysis.ipynb
correlation.runner  := $(NOTEBOOK)
correlation.inputs  := data/panel_data.csv
correlation.outputs := $(OUT_FIG_DIR)/correlation.pdf $(OUT_TBL_DIR)/correlation.tex $(OUT_PROV_DIR)/correlation.yml
correlation.args    := correlation

# julia_demo analysis (Julia via juliacall in Python notebook)
julia_demo.script  := notebooks/julia_demo.ipynb
julia_demo.runner  := $(NOTEBOOK)
julia_demo.inputs  := data/panel_data.csv
julia_demo.outputs := $(OUT_FIG_DIR)/julia_demo.pdf $(OUT_TBL_DIR)/julia_demo.tex $(OUT_PROV_DIR)/julia_demo.yml
julia_demo.args    := julia_demo

# did_example analysis (Difference-in-Differences; Julia FixedEffectModels backend)
did_example.script  := run_did.py
did_example.runner  := $(PYTHON)
did_example.inputs  := $(DATA)
did_example.outputs := $(OUT_FIG_DIR)/did_example.pdf $(OUT_TBL_DIR)/did_example.tex $(OUT_PROV_DIR)/did_example.yml
did_example.args    := --data=$(DATA) --figure=$(OUT_FIG_DIR)/did_example.pdf --table=$(OUT_TBL_DIR)/did_example.tex --out-meta=$(OUT_PROV_DIR)/did_example.yml

# ------------------------------------------------------------------------------
# Rule Generator Macro
# ------------------------------------------------------------------------------
# Takes an analysis name and generates Make rules for it.
# Uses grouped targets (&:) so all outputs are built by one command.
#
# Automatically detects .ipynb files and uses papermill if needed:
#   - Checks if .ipynb exists alongside .py
#   - If both exist, .ipynb takes priority
#   - Notebook execution creates executed version in output/executed_notebooks/
#
# Usage: $(call make-analysis-rule,<analysis_name>)

define make-analysis-rule

# Auto-detect script type if .ipynb exists
# Priority: .ipynb > .py (assumes .py was generated from .ipynb)
ifneq ($(suffix $($(1).script)),.ipynb)
  # Check if .ipynb version exists
  IPYNB_VERSION := $(dir $($(1).script))$(basename $(notdir $($(1).script))).ipynb
  ifneq ($(wildcard $(IPYNB_VERSION)),)
    $(1).script := $(IPYNB_VERSION)
    $(1).runner := $(NOTEBOOK)
  endif
endif

# For notebooks, update args to include papermill parameters and executed output path
ifeq ($(suffix $($(1).script)),.ipynb)
  # Compute executed notebook path directly in run_cmd (no intermediate variable)
  $(1).run_cmd := $($(1).runner) $($(1).script) $(OUT_EXEC_NB_DIR)/$(basename $(notdir $($(1).script)))_executed.ipynb -p study $($(1).args) $(EXTRA_ARGS) $($(1)_EXTRA_ARGS)
else
  $(1).run_cmd := $($(1).runner) $($(1).script) $($(1).args) $(EXTRA_ARGS) $($(1)_EXTRA_ARGS)
endif

# Grouped target: all outputs built together
$($(1).outputs) &: $($(1).script) $($(1).inputs) | $(OUT_FIG_DIR) $(OUT_TBL_DIR) $(OUT_PROV_DIR) $(OUT_LOG_DIR) $(OUT_EXEC_NB_DIR)
	@echo "========================================"
	@echo "Running analysis: $(1)"
	@echo "========================================"
	@echo "Script:  $($(1).script)"
	@echo "Runner:  $($(1).runner)"
	@echo "Outputs: $($(1).outputs)"
	@echo ""
	@set -o pipefail; $$($(1).run_cmd) 2>&1 | tee $(OUT_LOG_DIR)/$(1).log
	@echo ""
	@echo "✓ $(1) complete"
	@echo "  Outputs:"
	@$(foreach out,$($(1).outputs),echo "    - $(out)";)
	@echo "Built: $(1)" >> .make_build_marker

# Phony target for convenient invocation (e.g., "make price_base")
.PHONY: $(1)
$(1): $($(1).outputs)

endef

# ------------------------------------------------------------------------------
# Generate Rules for All Analyses
# ------------------------------------------------------------------------------
# Apply the template to each analysis defined in ANALYSES variable

$(foreach analysis,$(ANALYSES),$(eval $(call make-analysis-rule,$(analysis))))

# Ensure output directories exist
$(OUT_FIG_DIR) $(OUT_TBL_DIR) $(OUT_PROV_DIR) $(OUT_LOG_DIR) $(OUT_EXEC_NB_DIR):
	@mkdir -p $@

# Remove an example/analysis everywhere it's wired in (Makefile block + ANALYSES,
# config.py STUDIES, example script, output/ artifacts). Dry-run by default;
# pass APPLY=1 to execute. See scripts/remove_analysis.py for what it won't touch.
#   make remove-analysis NAME=julia_demo            # preview
#   make remove-analysis NAME=julia_demo APPLY=1    # do it
.PHONY: remove-analysis
remove-analysis:
	@test -n "$(NAME)" || { echo "Usage: make remove-analysis NAME=<analysis> [APPLY=1]"; exit 1; }
	@# $(PYTHON), not bare python3: the house rule is that interpreters are
	@# reached through env/scripts/runpython so PYTHONPATH, DATA_DIR and the
	@# Julia bridge are set. This script edits config.py and the Makefile, so a
	@# different interpreter reading a different environment is exactly the kind
	@# of surprise the rule exists to prevent.
	@$(PYTHON) scripts/remove_analysis.py "$(NAME)" $(if $(APPLY),--apply,)

# ==============================================================================
# Data checksums
# ==============================================================================
# data/CHECKSUMS.txt pins the INPUTS; output/provenance/*.yml records what each
# result was built from. Both are needed: provenance tells you which data
# produced a figure, checksums tell you whether that data has since changed.
#
# The file was hand-maintained until 2026-08-17 and had drifted -- the committed
# housing_panel.csv no longer matched its recorded hash, and panel_data.csv was
# not listed at all. `make pre-submit` is the only thing that reads it, and that
# command was a silent no-op, so nothing reported the drift. Regenerate rather
# than edit.
.PHONY: data-checksums data-checksums-check
data-checksums:
	@env/scripts/runpython scripts/update_checksums.py

data-checksums-check:
	@env/scripts/runpython scripts/update_checksums.py --check

# ==============================================================================
# Acceptance test: do we still produce the numbers we published?
# ==============================================================================
# `make diff-outputs` compares output/ against paper/, which is the right check
# when paper/ is present -- but paper/ is gitignored, because this template
# intends it to be a SEPARATE repository synced with Overleaf. So on a CI
# runner, or in a fresh clone, there is no reference and the comparison has
# nothing to do. The check does not fail; it simply does not happen.
#
# env/baseline/published.json closes that hole: a small record of the published
# numbers, committed INSIDE the analysis repository, so the claim "the code
# still produces what we published" can be checked by anyone who clones it with
# no manuscript anywhere in sight.
#
# A difference is a failure unless it is listed under `deviations` with a
# reason. Numbers are allowed to change; changing them unnoticed is not.
.PHONY: check-baseline check-baseline-record
check-baseline:
	@env/scripts/runpython env/scripts/check_baseline.py

# Records current outputs AS the baseline. This agrees with the pipeline by
# construction -- see the warning it prints before you rely on it.
check-baseline-record:
	@env/scripts/runpython env/scripts/check_baseline.py --record

# ==============================================================================
# Publishing
# ==============================================================================
# Publishes build outputs from output/ to paper/ with provenance tracking.
# Git safety checks prevent publishing from dirty tree or outdated branch.
#
# Two modes of selective publishing:
#   1. Analysis-level: PUBLISH_ANALYSES="price_base remodel_base"
#      Publishes ALL outputs from specified analyses
#   2. File-level: PUBLISH_FILES="output/figures/price_base.pdf output/tables/custom.tex"
#      Publishes only specified files (for fine-grained control)
#
# Examples:
#   make publish                                    # Publish all analyses
#   make publish PUBLISH_ANALYSES="price_base"     # Publish all outputs from price_base
#   make publish PUBLISH_FILES="output/figures/price_base.pdf"  # Publish only one figure

PUBLISH_ANALYSES ?= $(ANALYSES)
PUBLISH_FILES ?=  # Optional: space-separated paths like "output/figures/x.pdf output/tables/y.tex"
REQUIRE_CURRENT_HEAD ?= 0  # Set to 1 to ensure all artifacts from current HEAD
ALLOW_DIRTY ?= 0  # Set to 1 to allow publishing from dirty working tree (not recommended)
REQUIRE_NOT_BEHIND ?= 1  # Set to 0 to allow publishing when behind upstream
PUBLISH_STAMP_DIR := .publish_stamps

.PHONY: publish publish-force
publish:
	# No pre-flight `repro-check` here. It used to be called with
	# --allow-dirty/--require-not-behind/--require-current-head/--artifacts,
	# none of which that command accepts -- repro-check takes only --strict and
	# --repo-root. The flags are publish's own, and the git gating they name is
	# enforced where it belongs: inside publish_analyses, invoked by the stamp
	# rules below with exactly these values. The stray call was invisible while
	# `python -m repro_tools.cli` had no entry point and ignored everything.
	@echo ""
	@echo "=========================================="
	@echo "Publishing outputs to paper/..."
	@echo "=========================================="
	@echo ""
ifdef PUBLISH_FILES
	@echo "Publishing mode: File-level selection"
	@echo "Files: $(PUBLISH_FILES)"
	@echo ""
	@$(MAKE) --no-print-directory publish-files
else
	@echo "Publishing mode: Analysis-level selection"
	@echo "Analyses: $(PUBLISH_ANALYSES)"
	@echo ""
	@$(MAKE) --no-print-directory publish-figures publish-tables
endif
	@if [ -f .publish_marker ]; then \
		echo ""; \
		echo "=========================================="; \
		echo "✓ Publishing complete!"; \
		echo "=========================================="; \
		echo ""; \
		echo "Updated: paper/provenance.yml"; \
		echo ""; \
		rm -f .publish_marker; \
	else \
		echo ""; \
		echo "=========================================="; \
		echo "✓ Nothing to publish - all up-to-date"; \
		echo "=========================================="; \
		echo ""; \
		echo "Published analyses: $(PUBLISH_ANALYSES)"; \
		echo "  - paper/figures/"; \
		echo "  - paper/tables/"; \
		echo "  - paper/provenance.yml"; \
		echo ""; \
		echo "To force re-publish: make publish-force"; \
		echo ""; \
	fi

# Force re-publish even if up-to-date
publish-force:
	@rm -rf $(PUBLISH_STAMP_DIR)
	@$(MAKE) publish

# Publish all figures (prints header, then processes individual stamps)
.PHONY: publish-figures
publish-figures:
	@echo "Figures:"
	@$(MAKE) --no-print-directory -s $(addprefix $(PUBLISH_STAMP_DIR)/,$(addsuffix .figures.stamp,$(PUBLISH_ANALYSES)))

# Publish all tables (prints header, then processes individual stamps)
.PHONY: publish-tables
publish-tables:
	@echo "Tables:"
	@$(MAKE) --no-print-directory -s $(addprefix $(PUBLISH_STAMP_DIR)/,$(addsuffix .tables.stamp,$(PUBLISH_ANALYSES)))

# Publish specific files (file-level selection)
.PHONY: publish-files
publish-files:
	@for file in $(PUBLISH_FILES); do [ -f "$$file" ] || { echo "Error: File not found: $$file"; exit 1; }; done
	@$(REPRO_PUBLISH) files $(PUBLISH_FILES) \
	  --paper-root $(PAPER_DIR) \
	  --project-root $(REPO_ROOT) \
	  --allow-dirty 0 \
	  --require-not-behind 1
	@touch .publish_marker

# Individual stamp files (for incremental publishing)
$(PUBLISH_STAMP_DIR)/%.figures.stamp: $(OUT_FIG_DIR)/%.pdf $(OUT_PROV_DIR)/%.yml
	@mkdir -p $(PUBLISH_STAMP_DIR) $(PAPER_FIG_DIR)
	@$(REPRO_PUBLISH) analyses "$*" \
	  --paper-root $(PAPER_DIR) \
	  --project-root $(REPO_ROOT) \
	  --kind figures \
	  --allow-dirty 0 \
	  --require-not-behind 1 \
	  --require-current-head $(REQUIRE_CURRENT_HEAD)
	@touch $@
	@touch .publish_marker

$(PUBLISH_STAMP_DIR)/%.tables.stamp: $(OUT_TBL_DIR)/%.tex $(OUT_PROV_DIR)/%.yml
	@mkdir -p $(PUBLISH_STAMP_DIR) $(PAPER_TBL_DIR)
	@$(REPRO_PUBLISH) analyses "$*" \
	  --paper-root $(PAPER_DIR) \
	  --project-root $(REPO_ROOT) \
	  --kind tables \
	  --allow-dirty 0 \
	  --require-not-behind 1 \
	  --require-current-head $(REQUIRE_CURRENT_HEAD)
	@touch $@
	@touch .publish_marker

# ==============================================================================
# JOURNAL SUBMISSION PACKAGE
# ==============================================================================
# BEGIN AUTHOR-ONLY

.PHONY: journal-package
journal-package:
	@echo "Creating journal submission package with git repository..."
	@echo ""
	@echo "Excluding directories listed in JOURNAL_EXCLUDE:"
	@grep '^[a-z]' JOURNAL_EXCLUDE 2>/dev/null || echo "  (JOURNAL_EXCLUDE file not found)"
	@echo ""
	@rm -rf replication-package
	@mkdir -p replication-package
	@git archive --format=tar HEAD | tar -x -C replication-package/
	@# Vendor EVERY submodule, read from .gitmodules -- never a hardcoded name,
	@# and never `cp -r`.
	@#
	@# `git archive` writes a gitlink for a submodule rather than its contents, so
	@# each arrives as an empty directory unless it is vendored back. Naming one
	@# submodule means the next one added ships empty and silent -- which is
	@# exactly what happened in fire on 2026-08-19, where the package then told
	@# its reader to run `git submodule update --init --recursive`. A journal
	@# editor has an archive, not a clone: no submodule to update, no remote to
	@# reach.
	@#
	@# `git archive` inside each submodule rather than `cp -r`, because a
	@# recursive copy takes the whole working tree. lib/repro-tools carries a
	@# 79 MB .venv here, full of absolute symlinks into this machine's home
	@# directory -- broken on arrival for anyone else.
	@#
	@# `CDPATH= cd` because cd PRINTS the resolved directory when it resolves
	@# through CDPATH, and here that print would go straight down the pipe into
	@# tar ("This does not look like a tar archive").
	@set -e; \
	if [ -f .gitmodules ]; then \
		git config -f .gitmodules --get-regexp '^submodule\..*\.path$$' \
		| awk '{print $$2}' \
		| while read -r sub; do \
			echo "  • Vendoring $$sub (submodule -> regular files)..."; \
			if [ ! -d "$$sub" ] || [ -z "$$(ls -A "$$sub" 2>/dev/null)" ]; then \
				echo "    ✗ $$sub is not checked out; run: git submodule update --init --recursive" >&2; \
				exit 1; \
			fi; \
			rm -rf "replication-package/$$sub"; \
			mkdir -p "replication-package/$$sub"; \
			(CDPATH= cd -- "$$sub" && git archive --format=tar HEAD) \
				| tar -x -C "replication-package/$$sub"; \
			echo "    ✓ $$sub vendored ($$(find "replication-package/$$sub" -type f | wc -l | tr -d ' ') files)"; \
		done; \
		rm -f replication-package/.gitmodules; \
	fi
	@# Assert the result rather than assuming it. All three failures are silent.
	@set -e; \
	empty="$$(find replication-package/lib -mindepth 1 -maxdepth 1 -type d -empty 2>/dev/null || true)"; \
	if [ -n "$$empty" ]; then \
		echo "  ✗ empty directories left in the package (unvendored submodules):" >&2; \
		echo "$$empty" >&2; exit 1; \
	fi; \
	if [ -e replication-package/.gitmodules ]; then \
		echo "  ✗ .gitmodules survived into the package" >&2; exit 1; \
	fi; \
	links="$$(find replication-package -type l 2>/dev/null || true)"; \
	if [ -n "$$links" ]; then \
		echo "  ✗ symlinks in the package (not portable to every reviewer):" >&2; \
		echo "$$links" >&2; exit 1; \
	fi; \
	echo "  ✓ package is self-contained: no submodules, no symlinks, no git required"
	@echo "Removing excluded directories..."
	@cd replication-package && rm -rf data-construction notes dev-notes paper JOURNAL_EXCLUDE .github .vscode .dir-locals.el .editorconfig .mypy_cache .ruff_cache logs TEMPLATE_USAGE.md COAUTHOR_SETUP.md 2>/dev/null || true
	@echo "Generating clean Makefile (removing AUTHOR-ONLY sections)..."
	@sed '/^# BEGIN AUTHOR-ONLY/,/^# END AUTHOR-ONLY/d' Makefile > replication-package/Makefile.tmp
	@mv replication-package/Makefile.tmp replication-package/Makefile
	@echo "Initializing git repository..."
	@cd replication-package && git init
	@cd replication-package && git add -A
	@cd replication-package && git commit -m "Initial commit: Replication package for journal submission"
	@echo ""
	@echo "✓ Created: replication-package/ (git repository)"
	@echo ""
	@echo "Repository status:"
	@cd replication-package && git log --oneline
	@cd replication-package && echo "" && git status
	@echo ""
	@echo "Verification:"
	@test ! -d replication-package/data-construction && test ! -d replication-package/notes && test ! -d replication-package/paper && echo "  ✓ Excluded directories removed" || echo "  ✗ WARNING: Some excluded directories still present"
	@# Anchored to a target definition. Unanchored, this matched the word
	@# anywhere -- including in a comment -- so it warned on every clean build.
	@# A check that cries wolf is one people learn to ignore, which costs more
	@# than the check was ever worth.
	@grep -qE "^journal-package[a-z-]*:" replication-package/Makefile && echo "  ✗ WARNING: journal-package target still in Makefile" || echo "  ✓ Clean Makefile for journal editors"
	@echo ""
	@echo "Next steps:"
	@echo "  1. Review: cd replication-package && git log -p"
	@echo "  2. Test: cd replication-package && make environment && make all"
	@echo "  3. Create GitHub repo: gh repo create your-project-replication --public --source=replication-package --push"
	@echo "  4. Or create archive: make journal-package-tarball"
	@echo ""

.PHONY: journal-package-tarball
journal-package-tarball:
	@if [ -d replication-package ]; then \
		EXISTED=1; \
	else \
		EXISTED=0; \
		$(MAKE) journal-package; \
	fi; \
	echo "Creating tarball from journal package..."; \
	tar czf replication-package.tar.gz replication-package/; \
	if [ $$EXISTED -eq 0 ]; then \
		rm -rf replication-package; \
	fi; \
	echo "✓ Created: replication-package.tar.gz"

.PHONY: journal-package-zip
journal-package-zip:
	@if [ -d replication-package ]; then \
		EXISTED=1; \
	else \
		EXISTED=0; \
		$(MAKE) journal-package; \
	fi; \
	echo "Creating ZIP from journal package..."; \
	zip -rq replication-package.zip replication-package/; \
	if [ $$EXISTED -eq 0 ]; then \
		rm -rf replication-package; \
	fi; \
	echo "✓ Created: replication-package.zip"

.PHONY: clean-journal
clean-journal:
	@echo "Removing journal package artifacts..."
	@rm -rf replication-package replication-package.tar.gz replication-package.zip
	@echo "✓ Cleaned journal package"

# END AUTHOR-ONLY

# ==============================================================================
# Help & Info Targets
# ==============================================================================

# Default target: brief guidance
.PHONY: default
default:
	@echo ""
	@echo "=========================================="
	@echo "  Reproducible Research Template"
	@echo "=========================================="
	@echo ""
	@echo "ESSENTIAL COMMANDS:"
	@echo "  make check-prereq       Check system prerequisites (before install)"
	@echo "  make environment        Setup Python/Julia/Stata (~10 min)"
	@echo "  make update-environment Get latest updates + reinstall environment"
	@echo "  make all                Run all analyses (~5 min)"
	@echo "  make verify             Quick environment check (~1 min)"
	@echo "  make test               Run test suite"
	@echo "  make check              Run all quality checks (lint + format + type + test)"
	@echo "  make check-baseline     Verify tables still match the published numbers"
	@echo "  make publish            Publish to paper/"
	@echo "  make clean              Remove outputs"
	@echo ""
	@echo "MAINTAINER:"
	@echo "  make bump-version VERSION=X.Y.Z  Set version everywhere + roll CHANGELOG"
	@echo ""
	@echo "HELP:"
	@echo "  make help             Show all available commands"
	@echo "  make info             Show comprehensive project information"
	@echo "  make list-analyses    List all available analyses"
	@echo "  make list-analyses-verbose  ...with each one's configuration"
	@echo "  make remove-analysis NAME=<name>         Preview removing an analysis"
	@echo "  make remove-analysis NAME=<name> APPLY=1 ...and do it"
	@echo "  make show-analysis-<name>  Show config for specific analysis"
	@echo ""
	@echo "VS CODE USERS:"
	@echo "  Prefer GUI? See GETTING_STARTED_VSCODE.md"
	@echo "  Press Ctrl+Shift+P → 'Tasks: Run Task' to browse all tasks"
	@echo "  Press Ctrl+Shift+B to build everything"
	@echo ""
	@echo "DOCUMENTATION:"
	@echo "  README.md             Project overview and quick start"
	@echo "  QUICKSTART.md         5-minute getting started guide"
	@echo "  GETTING_STARTED_VSCODE.md  VS Code integration guide"
	@echo "  docs/                 Complete documentation"
	@echo ""

.PHONY: help
help:
	@echo ""
	@echo "================================================================"
	@echo "  Research Template Makefile"
	@echo "================================================================"
	@echo ""
	@echo "PRE-FLIGHT:"
	@echo "  make check-prereq       Check system prerequisites (before install)"
	@echo "  make private-init       Set up private maintainer overlay (notes, private agent rules)"
	@echo "  make bump-version VERSION=X.Y.Z  Set the version everywhere + roll CHANGELOG (maintainer)"
	@echo ""
	@echo "ENVIRONMENT:"
	@echo "  make environment        Setup Python 3.12 + Julia + Stata (~10 min)"
	@echo "  make update-environment Get latest updates + reinstall environment"
	@echo "  make verify             Quick environment check (~1 min)"
	@echo "  make examples           Run example scripts (Python/Julia)"
	@echo "  make sample-python      Run Python example"
	@echo "  make sample-julia       Run Julia example"
	@echo "  make sample-juliacall   Run Python/Julia interop example"
	@echo "  make sample-stata       Run Stata example (if installed)"
	@echo ""
	@echo "RE-PINNING (deliberate; never part of a normal build):"
	@echo "  make -C env python-relock   uv lock --upgrade, then re-verify"
	@echo "  make -C env julia-relock    Pkg.update(), rewrites env/Manifest.toml"
	@echo "  make -C env julia-pin       Turn on the Julia pin check (a project, not the template)"
	@echo "  make -C env julia-check-pin Fail unless env/Manifest.toml matches its hash"
	@echo "  make -C env julia-check     Report the Julia juliacall resolves"
	@echo "  make -C env python-paths    Show where the Python pins live"
	@echo "  make -C env stata-list      List packages in the local adopath"
	@echo "  After any relock: make check-baseline, or the new pin is untested."
	@echo ""
	@echo "BUILD:"
	@echo "  make all              Run all analyses (~5 min)"
	@echo "  make price_base       Run price_base analysis only"
	@echo "  make remodel_base     Run remodel_base analysis only"
	@echo ""
	@echo "VERIFICATION:"
	@echo "  make check-baseline   Compare tables against env/baseline/published.json"
	@echo "  make check-baseline-record  Record CURRENT outputs as the baseline (read its warning)"
	@echo "  make data-checksums-check  Verify data/ against CHECKSUMS.txt"
	@echo "  make test-outputs     Verify all expected outputs exist"
	@echo "  make test-fast        Run the suite without the slow tests (~1 min)"
	@echo "  make test             Run test suite (pytest, ~7 min)"
	@echo "  make test-cov         Run tests with coverage report"
	@echo "  make system-info      Log computational environment"
	@echo "  make diff-outputs     Compare current vs published outputs"
	@echo ""
	@echo "PUBLISH:"
	@echo "  make publish          Publish all analyses to paper/"
	@echo "  make publish PUBLISH_ANALYSES='price_base'  # Publish specific analyses"
	@echo "  make publish PUBLISH_FILES='output/figures/x.pdf output/tables/y.tex'  # Publish specific files"
	@echo "  make publish REQUIRE_CURRENT_HEAD=1  # Strict mode (require current HEAD)"
	@echo "  make publish-force    Force re-publish even if up-to-date"
	@echo "  make publish-figures  Publish figures only"
	@echo "  make publish-tables   Publish tables only"
	@echo "  make publish-files    Publish named files (see PUBLISH_FILES above)"
	@echo ""
	@echo "TESTING & QUALITY:"
	@echo "  make test             Run pytest test suite"
	@echo "  make test-cov         Run tests with coverage report"
	@echo "  make lint             Run code linter (ruff)"
	@echo "  make format           Auto-format code (ruff format + fixes)"
	@echo "  make format-check     Check formatting without changes"
	@echo "  make type-check       Run type checker (mypy)"
	@echo "  make check            Run all quality checks (lint + format + type + test)"
	@echo "  make diff-outputs     Compare current vs published outputs"
	@echo "  make pre-submit       Run pre-submission checklist"
	@echo "  make pre-submit-strict  Strict pre-submission checks"
	@echo "  make replication-report  Generate replication report (HTML)"
	@echo ""
	@echo "JOURNAL SUBMISSION (AUTHOR-ONLY):"
	@echo "  make journal-package         Create clean replication package"
	@echo "  make journal-package-tarball Create .tar.gz archive"
	@echo "  make journal-package-zip     Create .zip archive"
	@echo "  make clean-journal           Remove package artifacts"
	@echo ""
	@echo "TEMPLATE MAINTENANCE (this repo only, not generated projects):"
	@echo "  make instance         Bootstrap a disposable instance into a sibling dir"
	@echo "  make instance-list    List generated instances"
	@echo "  make instance-clean   Remove every generated instance"
	@echo "  make test-variants    Run the suite against each pruned variant"
	@echo ""
	@echo "CLEANUP:"
	@echo "  make clean            Remove all outputs"
	@echo "  make cleanall         Remove outputs + environments"
	@echo ""
	@echo "HELP:"
	@echo "  make                  Show brief guidance"
	@echo "  make help             Show this detailed command reference"
	@echo "  make info             Show comprehensive project information"
	@echo ""
	@echo "UTILITY COMMANDS:"
	@echo "  make list-analyses    List all available analyses"
	@echo "  make list-analyses-verbose  ...with each one's configuration"
	@echo "  make remove-analysis NAME=<name>         Preview removing an analysis"
	@echo "  make remove-analysis NAME=<name> APPLY=1 ...and do it"
	@echo "  make show-analysis-<name>  Show detailed config for specific analysis"
	@echo "  make check-deps         Check Python/Julia/data dependencies"
	@echo "  make dryrun             Show what would be built (without building)"
	@echo "  make update-submodules  Update repro-tools (submodule only)"
	@echo "  make update-environment Update repro-tools AND reinstall environment"
	@echo ""

# Read from pyproject.toml, never restated.
#
# This line used to be a literal `@echo "  Version: 2.0.2"`, and by 2026-08-19
# pyproject.toml, _version.py and CITATION.cff all said 2.2.0 while `make info`
# still said 2.0.2. lib/repro-tools/scripts/bump_version.py updates those three and the
# CHANGELOG; it never knew about this one, so every release silently widened the
# gap. sed rather than python so `make info` works before `make environment`.
TEMPLATE_VERSION := $(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)

.PHONY: info
info:
	@echo "=============================================================================="
	@echo "  Reproducible Research Template - Project Information"
	@echo "  Version: $(TEMPLATE_VERSION)"
	@echo "=============================================================================="
	@echo ""
	@echo "PROJECT STRUCTURE:"
	@echo "  env/                     Software environments (Python/Julia/Stata)"
	@echo "  data/                    Input datasets (CSV files)"
	@echo "  run_analysis.py          Analysis driver (figure + table + provenance)"
	@echo "  notebooks/               Notebook analyses, executed via papermill"
	@echo "  output/                  Build outputs (ephemeral, can be rebuilt)"
	@echo "    ├─ figures/            Generated PDFs"
	@echo "    ├─ tables/             Generated LaTeX tables"
	@echo "    ├─ provenance/         Per-artifact build records"
	@echo "    └─ logs/               Build logs"
	@echo "  paper/                   Published artifacts (permanent)"
	@echo "    ├─ figures/            Published figures"
	@echo "    ├─ tables/             Published tables"
	@echo "    └─ provenance.yml      Aggregated publication provenance"
	@echo "  env/                     Environment setup (Python/Julia/Stata)"
	@echo "  docs/                    Documentation (10 guides)"
	@echo "  tests/                   Test suite (pytest)"
	@echo "  env/examples/            Sample scripts (Python/Julia/Stata)"
	@echo ""
	@echo "PIPELINE FLOW:"
	@echo "  1. make environment      → Install Python 3.12, Julia, Stata packages"
	@echo "     Runtime: ~10 min      → Creates .venv/ (~2GB), .julia/ (~500MB)"
	@echo ""
	@echo "  2. make verify           → Quick smoke test"
	@echo "     Runtime: ~1 min       → Checks environment, packages, data"
	@echo ""
	@echo "  3. make all              → Run all analyses"
	@echo "     Runtime: ~5 min       → Creates figures, tables, provenance"
	@echo "     ├─ make price_base    → Price analysis (Figure + Table)"
	@echo "     └─ make remodel_base  → Remodel analysis (Figure + Table)"
	@echo ""
	@echo "  4. make test-outputs     → Verify outputs exist"
	@echo "     Runtime: <1 min       → Checks all expected files present"
	@echo ""
	@echo "  5. make publish          → Publish to paper/"
	@echo "     Runtime: <1 min       → Copies outputs + updates provenance"
	@echo ""
	@echo "EXPECTED OUTPUTS:"
	@echo "  Figures:  2 PDFs (price_base.pdf, remodel_base.pdf)"
	@echo "  Tables:   2 LaTeX files (price_base.tex, remodel_base.tex)"
	@echo "  Provenance: 2 YAML files (build records)"
	@echo "  Total runtime: ~15 min first run (10 min environment + 5 min build)"
	@echo "  Disk usage:    ~3 GB (2 GB environment + 1 GB data/cache)"
	@echo ""
	@echo "SYSTEM REQUIREMENTS:"
	@echo "  OS:        Linux, macOS (Windows via WSL2)"
	@echo "  RAM:       8 GB minimum, 16 GB recommended"
	@echo "  CPU:       Multi-core recommended (parallel: make -j4)"
	@echo "  Software:  Git, Make 4.3+, Conda/Mamba (auto-installed if missing)"
	@echo ""
	@echo "KEY DOCUMENTATION:"
	@echo "  Quick start:         README.md, QUICKSTART.md"
	@echo "  Journal editors:     docs/journal_editor_readme.md (1-page guide)"
	@echo "  Paper → outputs:     docs/paper_output_mapping.md"
	@echo "  Expected results:    docs/expected_outputs.md"
	@echo "  Environment setup:   docs/environment.md"
	@echo "  Provenance system:   docs/provenance.md"
	@echo "  Publishing workflow: docs/publishing.md"
	@echo "  Troubleshooting:     docs/troubleshooting.md"
	@echo "  Data access:         DATA_AVAILABILITY.md"
	@echo "  Directory structure: docs/directory_structure.md"
	@echo ""
	@echo "TECHNOLOGY STACK:"
	@echo "  Primary:   Python 3.12 (pandas, matplotlib, pyyaml, pytest)"
	@echo "  Backend:   Julia 1.10-1.12 (via juliacall, auto-installed)"
	@echo "  Optional:  Stata (for Stata examples only, not required)"
	@echo "  Tools:     GNU Make 4.3+, Git, uv"
	@echo ""
	@echo "PROVENANCE TRACKING:"
	@echo "  Build time:    Records git state, input/output SHA256, command, timestamp"
	@echo "  Publish time:  Aggregates build records, tracks publication event"
	@echo "  Verification:  SHA256 checksums detect any modifications"
	@echo "  Safety checks: Refuses to publish from dirty tree or outdated branch"
	@echo ""
	@echo "COMMANDS OVERVIEW:"
	@echo "  make                 Show brief guidance"
	@echo "  make help            Show detailed command reference"
	@echo "  make info            Show this comprehensive information"
	@echo ""
	@echo "GETTING HELP:"
	@echo "  Issues:     Check docs/troubleshooting.md first"
	@echo "  Logs:       Check output/logs/ for detailed error traces"
	@echo "  Tests:      make test (run test suite)"
	@echo "  Examples:   make examples (test environment)"
	@echo ""

# ==============================================================================
# Utility Targets
# ==============================================================================
# Inspired by housing-analysis/Makefile utility commands

.PHONY: list-analyses list-analyses-verbose show-analysis

# List all available analyses
list-analyses:
	@echo "Available analyses:"
	@$(foreach analysis,$(ANALYSES), \
		echo "  - $(analysis)"; \
	)

# List analyses with more detail
list-analyses-verbose:
	@echo "Available analyses (with configuration):"
	@$(foreach analysis,$(ANALYSES), \
		echo "  - $(analysis)"; \
		echo "      Script:  $($(analysis).script)"; \
		echo "      Runner:  $($(analysis).runner)"; \
		echo "      Outputs: $(words $($(analysis).outputs)) files"; \
		echo ""; \
	)

# Show detailed configuration for a specific analysis
# Usage: make show-analysis-price_base
show-analysis-%:
	@echo "========================================"
	@echo "Analysis: $*"
	@echo "========================================"
	@echo "Script:  $($*.script)"
	@echo "Runner:  $($*.runner)"
	@echo ""
	@echo "Inputs:"
	@$(foreach input,$($*.inputs),echo "  - $(input)";)
	@echo ""
	@echo "Outputs:"
	@$(foreach output,$($*.outputs),echo "  - $(output)";)
	@echo ""
	@echo "Arguments:"
	@echo "  $($*.args)" | sed 's/--/\n  --/g'
	@echo ""
	@echo "To build:"
	@echo "  make $*"
	@echo ""
	@echo "To view logs:"
	@echo "  cat $(OUT_LOG_DIR)/$*.log"
	@echo "========================================"

