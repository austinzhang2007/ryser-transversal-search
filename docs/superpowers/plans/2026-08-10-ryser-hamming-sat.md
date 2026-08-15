# Order-11 Hamming-Bounded SAT Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run a reproducible, externally verifiable SAT search for reduced Latin squares within a strict Hamming radius that block every transversal of an audited target.

**Architecture:** A pure deterministic encoder creates a canonical Hamming-bounded master CNF. A separate audit layer strictly validates full solver models and independently scores candidates. The pinned external proof layer certifies only the frozen CNF's SAT model or UNSAT proof chain and never promotes a local Hamming-ball result to a Ryser certificate.

**Tech Stack:** CPython 3.13, existing `sat_master.py`, exact DP and cell-SAT verifiers, pinned Kissat 4.0.4, drat-trim, CakeML `cake_lpr`, pytest.

## Global Constraints

- The target must be a reduced Latin square and all target blockers come from a DP/enumeration agreement.
- The Hamming bound counts only the `(n-1)^2` interior cells fixed neither by the first row nor first column.
- SAT models are replayed against every clause before decoding.
- UNSAT is retained as a backend result unless DRAT, LRAT, and CakeML checks all pass.
- A local Hamming-ball certificate is never a Ryser conjecture certificate.
- Output paths are exclusive and existing artifacts are never overwritten.
- The workspace has no Git repository; do not fabricate commit evidence.

---

### Task 1: Deterministic Hamming CNF

**Files:**
- Create: `hamming_sat_search.py`
- Create: `tests/test_hamming_sat_search.py`

**Interfaces:**
- Consumes: `build_sat_master_cnf(order, positions)` and `cell_variable(order,row,column,symbol)`.
- Produces: `HammingMasterCNF`, `build_hamming_master(target, max_changes, exclusions=())`, and `canonical_hamming_dimacs(cnf)`.

- [ ] **Step 1: Write failing construction tests**

Test exact variable/clause streams for `k=0`, `0<k<(n-1)^2`, and a redundant large bound; reject booleans, negative bounds, non-reduced targets, malformed exclusions, and duplicate exclusions.

- [ ] **Step 2: Run the focused tests and verify RED**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_hamming_sat_search.py -k 'build or bound or exclusion'`

Expected: collection failure because `hamming_sat_search` does not exist.

- [ ] **Step 3: Implement the immutable model and Sinz counter**

Allocate `s[i,j]` variables consecutively after the base blocker auxiliaries; encode mismatch literals directly as negated target cell literals; append one full-interior no-good per excluded square.

- [ ] **Step 4: Exhaustively validate counter semantics**

For small literal sets, enumerate every Boolean assignment and compare CNF satisfiability over auxiliary variables with `sum(bits) <= k`.

- [ ] **Step 5: Run focused tests and compile**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_hamming_sat_search.py && /opt/anaconda3/bin/python -m py_compile hamming_sat_search.py tests/test_hamming_sat_search.py`

Expected: all tests pass and compile exits 0.

### Task 2: Strict SAT model and candidate audit

**Files:**
- Modify: `hamming_sat_search.py`
- Modify: `tests/test_hamming_sat_search.py`

**Interfaces:**
- Consumes: `HammingMasterCNF` and a full signed model.
- Produces: `decode_and_validate_hamming_model(cnf, model)` and `audit_hamming_candidate(cnf, square)`.

- [ ] **Step 1: Write failing adversarial model tests**

Cover missing variables, duplicates, zero, out-of-range literals, contradictory assignment, a full assignment that violates one frozen clause, a non-Latin decoded grid, radius overflow, blocker overlap, and excluded-square reuse.

- [ ] **Step 2: Verify RED**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_hamming_sat_search.py -k 'model or audit'`

Expected: imports or assertions fail only because the audit interfaces are absent.

- [ ] **Step 3: Implement full clause replay and independent audit**

Require assignments for exactly `1..num_variables`, evaluate every clause, decode only after replay, and compare exact DP, concrete enumeration, and cell-SAT. Return an immutable audit record with witness and hashes.

- [ ] **Step 4: Verify GREEN**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_hamming_sat_search.py`

Expected: all focused tests pass.

### Task 3: Generic pinned external CNF backend

**Files:**
- Modify: `external_sat_backend.py`
- Modify: `tests/test_external_sat_backend.py`
- Modify: `tests/test_hamming_sat_search.py`

**Interfaces:**
- Consumes: canonical DIMACS bytes plus an exact producer callback/hash set.
- Produces: `run_external_canonical_cnf(...)` with strict SAT model or DRAT→LRAT→CakeML verification; existing `run_external_sat_backend` remains behavior-compatible.

- [ ] **Step 1: Write failing generic-backend tests**

Use order-3/order-5 small Hamming CNFs for SAT and UNSAT, assert exact binary/source hashes, full-model replay, formal UNSAT flags, local-claim wording, and exclusive output semantics.

- [ ] **Step 2: Verify RED**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_external_sat_backend.py -k hamming`

Expected: failure because the generic backend entry point is absent.

- [ ] **Step 3: Extract the verified generic runner without weakening Task-1 checks**

Keep `canonical_dimacs(SatMasterCNF)` strict. Add a byte-oriented runner that first calls `validate_dimacs_bytes`, freezes producer hashes, validates tools before output creation, and reuses the existing strict solver/proof chain.

- [ ] **Step 4: Re-run all external backend fixtures**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_external_sat_backend.py tests/test_hamming_sat_search.py`

Expected: existing and new fixtures all pass.

### Task 4: Evidence-safe CLI and durable experiments

**Files:**
- Modify: `hamming_sat_search.py`
- Modify: `tests/test_hamming_sat_search.py`
- Create: `artifacts/phase5_hamming_k17.json`
- Create: `artifacts/phase5_hamming_k17_candidate.txt`
- Create: `artifacts/phase5_hamming_k16.json`
- Create: `artifacts/phase5_hamming_k16_candidate.txt`

**Interfaces:**
- Consumes: target path, `--max-changes`, optional exclusions, pinned toolchain manifest, and exclusive output paths.
- Produces: canonical CNF/certificate directory plus JSON and candidate square with complete provenance.

- [ ] **Step 1: Write failing CLI safety and replay tests**

Assert no output overwrite, no input/output alias, exact argument recording, source hashes, model replay, candidate audit, and non-certificate wording.

- [ ] **Step 2: Verify RED, implement CLI, then verify GREEN**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_hamming_sat_search.py -k cli`

Expected after implementation: all CLI tests pass.

- [ ] **Step 3: Reproduce radius 17 and 16 witnesses**

Run the CLI from `artifacts/best_order11.txt`, first with `--max-changes 17`, then 16. Require SAT model replay, Latin/reduced validation, Hamming bound, zero old-blocker overlap, DP/enumeration agreement, and cell-SAT witness.

- [ ] **Step 4: Solve radius 15 and continue downward**

Use a bounded exploratory run first. If UNSAT is reached, rerun without a time limit into a fresh certificate directory and require the complete formal chain before recording the local theorem.

### Task 5: Multi-solution low-transversal search

**Files:**
- Modify: `hamming_sat_search.py`
- Modify: `tests/test_hamming_sat_search.py`
- Modify: `research_log.md`

**Interfaces:**
- Consumes: a smallest SAT radius and a candidate limit.
- Produces: a stable sequence of exact no-goods and independently scored candidates; stops immediately at `T=0` for the global proof gate.

- [ ] **Step 1: Write failing no-good enumeration tests**

On order 5, require unique reduced candidates, exact exclusion of prior candidates, stable order for fixed solver configuration, and independent score audit for every item.

- [ ] **Step 2: Implement bounded enumeration and verify tests**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_hamming_sat_search.py -k enumerat`

Expected: all enumeration tests pass.

- [ ] **Step 3: Enumerate and score order-11 candidates**

At radii 16 and 17, enumerate multiple candidates, record every exact `T(L)`, and promote a square only if it improves the global 778 record.

- [ ] **Step 4: Run full regression and update the research log**

Run: `/opt/anaconda3/bin/python -m pytest -q && /opt/anaconda3/bin/python -m py_compile *.py tests/*.py`

Expected: zero test failures and compile exit 0. Record commands, seeds, CNF/certificate hashes, counts, failures, and the unchanged distinction between low positive `T` and zero.
