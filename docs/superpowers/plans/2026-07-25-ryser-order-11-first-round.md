# Ryser Order-11 First-Round Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run a reproducible first-round attack on order 11 with two
independent exact transversal verifiers, literature reproduction, baselines,
and Latin-trade search.

**Architecture:** A minimal standard-library Python toolchain separates Latin
validation, row-mask dynamic programming, cell-variable SAT/DRAT, generation,
and search. Immutable text fixtures and JSON experiment artifacts connect
published evidence to reproducible commands.

**Tech Stack:** CPython 3.13 standard library, pytest, DIMACS CNF, RUP-only DRAT.

## Global Constraints

- Symbols are integers `0..n-1`.
- Exact counts use unbounded Python integers.
- Search may normalize by isotopy/paratopy but may not impose unproved
  exhaustive symmetry restrictions.
- A counterexample claim requires a square, independent count zero, SAT UNSAT,
  and an externally checked proof certificate.
- Random runs record explicit seeds and parameters.

---

### Task 1: Literature fixtures and Latin validation

**Files:**
- Create: `README.md`
- Create: `research_log.md`
- Create: `latin_verifier.py`
- Create: `tests/test_latin_verifier.py`
- Create: `tests/data/order9_min68.txt`
- Create: `tests/data/order11_wanless_778.txt`

**Interfaces:**
- Produces: `parse_square(text) -> tuple[tuple[int, ...], ...]`,
  `validate_latin(square) -> ValidationResult`, and
  `normalize_reduced(square) -> tuple[tuple[int, ...], ...]`.

- [x] Write tests for valid cyclic squares, malformed rows, duplicate columns,
  and reduced normalization.
- [x] Run `python -m pytest tests/test_latin_verifier.py -q`; verify failure
  because `latin_verifier` does not exist.
- [x] Implement the three interfaces and CLI.
- [x] Re-run the focused tests and verify they pass.

### Task 2: Exact row-DP counter

**Files:**
- Create: `transversal_counter.py`
- Create: `tests/test_transversal_counter.py`

**Interfaces:**
- Consumes: `validate_latin`.
- Produces: `count_transversals(square) -> int` and
  `count_transversals_with_stats(square) -> CountResult`.

- [x] Write tests asserting counts `0` for cyclic order 2, `3` for cyclic
  order 3, `15` for cyclic order 5, and `68` for the literature order-9 square.
- [x] Run the focused tests and verify the missing-module failure.
- [x] Implement row-by-row mask DP with no SAT imports.
- [x] Re-run the focused tests and verify all exact values.

### Task 3: Independent SAT and DRAT verifier

**Files:**
- Create: `transversal_sat.py`
- Create: `tests/test_transversal_sat.py`

**Interfaces:**
- Produces: `encode_transversal_cnf(square) -> CNF`,
  `solve_transversal(square, proof_path=None) -> SatResult`, and
  `verify_rup_drat(cnf, proof) -> bool`.

- [x] Write tests for an order-3 SAT witness and an order-2 UNSAT proof.
- [x] Run the focused tests and verify the missing-module failure.
- [x] Implement independent cell-variable exact-one CNF, DPLL, recursive RUP
  proof clauses, DIMACS output, witness checking, and proof checking.
- [x] Re-run focused tests, then cross-check the order-9 fixture as SAT.

### Task 4: Baseline generation and measurement

**Files:**
- Create: `latin_generators.py`
- Create: `baseline_experiments.py`
- Create: `tests/test_latin_generators.py`
- Create: `artifacts/baseline_order11.json`

**Interfaces:**
- Produces: cyclic/affine constructors and
  `random_reduced_latin(n, rng) -> Square`.

- [x] Write tests for deterministic output, Latin validity, and reduction.
- [x] Verify focused test failure before implementation.
- [x] Implement randomized Latin-rectangle completion with backtracking.
- [x] Run a fixed-seed order-11 sample and persist every square hash and count.

### Task 5: Proper Latin-cycle trade search

**Files:**
- Create: `latin_trade_search.py`
- Create: `tests/test_latin_trade_search.py`
- Create: `artifacts/trade_search_order11.json`
- Create: `artifacts/best_order11.txt`

**Interfaces:**
- Produces: `enumerate_cycle_trades(square)`, `apply_trade(square, trade)`,
  and `anneal(square, seed, steps, temperature, tabu_tenure)`.

- [x] Write tests showing each enumerated row/column cycle trade preserves the
  Latin property and is reversible.
- [x] Verify focused test failure before implementation.
- [x] Implement exact-scored annealing with tabu keys and record checkpoints.
- [x] Run fixed-seed searches from the published 778 square and random
  baselines; persist the best literal square and exact count.

### Task 6: Exact CEGIS prototype

**Files:**
- Create: `cegis_search.py`
- Create: `tests/test_cegis_search.py`
- Create: `artifacts/cegis_order11_200.json`

**Interfaces:**
- Produces: `constrained_reduced_latin`, position blockers, and `run_cegis`.

- [x] Write blocker, exact-master, and even-order no-transversal tests.
- [x] Implement a reduced Latin backtracking master with cumulative blockers.
- [x] Run 200 order-11 CEGIS iterations with the independent SAT checker.

### Task 7: Final first-round verification

**Files:**
- Modify: `README.md`
- Modify: `research_log.md`

**Interfaces:**
- Consumes all prior CLIs and artifacts.
- Produces a fully reproducible status report without a counterexample claim
  unless \(T(L)=0\) passes every certificate gate.

- [x] Run the entire test suite from a clean process.
- [x] Run both exact verifiers on the order-9 and current best order-11
  fixtures.
- [x] Recompute all stored square hashes and artifact counts.
- [x] Record commands, versions, elapsed times, minimum count, and matrix in
  `research_log.md`.
