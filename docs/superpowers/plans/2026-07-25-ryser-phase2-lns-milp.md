# Ryser Phase-2 LNS and MILP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Escape the published order-11 `T=778` two-line local minimum with
proper multi-line bitrades and add a SciPy/HiGHS CEGIS master.

**Architecture:** `latin_lns.py` owns exact line-set completion and cached
exact scoring. `patternboost_search.py` owns learned candidate ranking,
annealing, tabu, and basin intensification. `milp_cegis.py` independently
encodes reduced Latin squares and position blockers as a binary MILP. Existing
DP and cell-SAT modules remain the scientific validators.

**Tech Stack:** CPython 3.13.9, NumPy 2.1.3, SciPy 1.15.3/HiGHS,
scikit-learn 1.6.1, pytest, standard-library exact DP and SAT.

## Global Constraints

- Every stored candidate is a literal valid Latin square.
- Model predictions and MILP objectives are heuristic; reported counts are
  exact DP results.
- Random set iteration is sorted before seeded selection.
- All outputs record seeds, commands, dependency versions, source hashes, and
  input hashes.
- A counterexample claim still requires the full certificate gate in
  `README.md`.

---

### Task 1: Exact multi-line completion

**Files:**
- Create: `latin_lns.py`
- Create: `tests/test_latin_lns.py`

**Interfaces:**
- Consumes: `latin_verifier.Square`, `normalize_reduced`, `require_latin`.
- Produces:
  `LineSetMove`,
  `generate_line_set_completions(square, orientation, lines, rng, limit,
  max_nodes)`,
  `apply_line_set_move(square, move)`.

- [x] **Step 1: Write failing row/column validity tests**

```python
def test_three_row_completions_are_distinct_latin_squares():
    moves = generate_line_set_completions(
        cyclic_square(5), "row", (0, 1, 2),
        random.Random(7), limit=4, max_nodes=50_000,
    )
    assert moves
    assert all(validate_latin(apply_line_set_move(cyclic_square(5), m)).is_latin
               for m in moves)
```

Also test invalid orientation, repeated/out-of-range lines, `limit<=0`, and
determinism.

- [x] **Step 2: Run red tests**

Run:
`/opt/anaconda3/bin/python -m pytest tests/test_latin_lns.py -q`

Expected: import failure because `latin_lns.py` does not exist.

- [x] **Step 3: Implement exact subarray completion**

Use column symbol masks, per-selected-row used-symbol masks, sorted MRV ties,
a seeded random candidate order, one fixed anchor column, normalized SHA-256
deduplication, and explicit node/candidate limits. Implement column moves by
transposing to the same row solver.

- [x] **Step 4: Run green tests and full regression**

Run the focused test, then `/opt/anaconda3/bin/python -m pytest -q`.

### Task 2: Cached exact scoring and proxy features

**Files:**
- Modify: `latin_lns.py`
- Modify: `tests/test_latin_lns.py`

**Interfaces:**
- Produces:
  `TransversalPrefixCache.from_square(square, changed_rows)`,
  `TransversalPrefixCache.count(candidate)`,
  `candidate_features(current, candidate, orientation, lines)`.

- [x] **Step 1: Write failing cache-equality tests**

For random order-5 and literature order-9 candidates, assert cached counts
equal `count_transversals(candidate)`. Assert the cache rejects a candidate
that changes an allegedly fixed row.

- [x] **Step 2: Run red tests**

Expected: missing `TransversalPrefixCache`.

- [x] **Step 3: Implement the cache**

Move unchanged rows first, save the exact `(column_mask, symbol_mask)` DP layer,
then process only changed rows per candidate. For column moves, callers score
the transposed current and candidate squares.

- [x] **Step 4: Implement deterministic features**

Return only numeric values: line count, orientation, Hamming distance,
intercalate count, pair-cycle counts, maximum pair-cycle count, and bounded
four-/six-row partial-transversal totals.

- [x] **Step 5: Run focused and full tests**

### Task 3: PatternBoost basin search

**Files:**
- Create: `patternboost_search.py`
- Create: `tests/test_patternboost_search.py`

**Interfaces:**
- Consumes: Task-1 moves/features, `latin_trade_search.anneal`, exact counter.
- Produces:
  `PatternBoostResult`,
  `rank_candidates(features, labels, seed)`,
  `run_patternboost(...)`.

- [x] **Step 1: Write failing ranking and search tests**

Assert that fewer than 32 labels produces deterministic exploration ordering;
32 or more labels produces deterministic model ranking; every labeled value
equals a fresh exact count; and a short order-5 run returns a valid square.

- [x] **Step 2: Run red tests**

Expected: import failure.

- [x] **Step 3: Implement deterministic ranking**

Fit `GradientBoostingRegressor(random_state=seed, n_estimators=64,
max_depth=2, learning_rate=0.05, loss="huber")`. Select predicted-best
candidates plus one seeded exploration candidate. Record predictions
separately from exact labels.

- [x] **Step 4: Implement basin hopping**

Generate 3--5 line alternatives, exact-score the selected candidates through
the prefix cache, accept with annealing/tabu, and every configured interval
call the existing two-line annealer for intensification. Never store a
predicted value in an exact-count field.

- [x] **Step 5: Add CLI and provenance**

Required CLI fields: input, seed, steps, pool size, exact candidates per step,
temperature, cooling, intensification steps, output JSON, and best-square
path.

- [x] **Step 6: Run focused and full tests**

### Task 4: MILP CEGIS master

**Files:**
- Create: `milp_cegis.py`
- Create: `tests/test_milp_cegis.py`

**Interfaces:**
- Produces:
  `build_milp(order, blockers, objective_seed)`,
  `solve_milp_master(...)`,
  `run_milp_cegis(...)`.

- [x] **Step 1: Write failing formulation tests**

Assert an unblocked order-3 model returns a reduced Latin square; every
returned square satisfies supplied position blockers; blocking every
transversal position of the unique reduced order-3 square makes the master
infeasible; and malformed blockers fail before SciPy is called.

- [x] **Step 2: Run red tests**

Expected: import failure.

- [x] **Step 3: Implement sparse MILP**

Use binary one-hot cell variables and binary missing-symbol variables. Build a
SciPy sparse constraint matrix with exact-one Latin constraints, reduced
bounds, blocker implications, and seeded integer objective coefficients.

- [x] **Step 4: Implement CEGIS loop and CLI**

After each feasible master solve, validate the Latin square, obtain an
independent SAT witness, exact-count the square, append its position blocker,
and store solver metadata and provenance.

- [x] **Step 5: Run focused and full tests**

### Task 5: Phase-2 experiments and independent verification

**Files:**
- Create: `artifacts/phase2_lns_scan.json`
- Create: `artifacts/patternboost_order11_run*.json`
- Create: `artifacts/patternboost_best_order11.txt`
- Create: `artifacts/milp_cegis_order11.json`
- Modify: `README.md`
- Modify: `research_log.md`
- Recreate: `artifacts/manifest.json`

**Interfaces:**
- Consumes all prior tasks.
- Produces a reproducible minimum and honest failure/status report.

- [x] **Step 1: Scan at least 100 high-order alternatives from 778**

Persist the exact count distribution and lowest candidate.

- [x] **Step 2: Run at least four fixed-seed PatternBoost trajectories**

Continue until at least 2,000 exact candidate evaluations total or a zero
candidate appears.

- [x] **Step 3: Run MILP CEGIS**

Stop at 300 blockers, backend infeasibility, a documented time/resource
limit, or a zero candidate.

- [x] **Step 4: Independently verify the phase minimum**

Run `latin_verifier.py`, `transversal_counter.py`, and
`transversal_sat.py`. If the count is zero, immediately generate CNF/DRAT and
pause the search until an external checker is available.

- [x] **Step 5: Run final regression and rebuild provenance**

Run `/opt/anaconda3/bin/python -m pytest -q`, `compileall`, update the research
log, delete the old manifest with `apply_patch`, and regenerate it from the
frozen source/artifact set.
