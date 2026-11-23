# Local verification entry points for you-bench.
#
# No hosted CI is used by this repository; every gate runs locally and is
# recorded in a receipt.

# List the available recipes.
default:
    @just --list

# Aggregate local gate: structure, format, lint, and tests.
quality:
    uv run python scripts/you_bench.py quality

# Structure-only gate: required files, symlink contract, publication hygiene.
structure:
    uv run python scripts/you_bench.py structure

# Run the test suite.
test:
    uv run pytest
