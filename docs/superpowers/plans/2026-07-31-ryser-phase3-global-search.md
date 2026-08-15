# Ryser Phase 3 Global Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run an all-transversal batched MILP-CEGIS search and a
Jacobson--Matthews globally connected proper-return search for order 11.

**Architecture:** `transversal_counter.py` supplies a simple concrete-position
enumerator. `milp_cegis.py` remains the validated one-master backend while
`batch_milp_cegis.py` owns batched cut generation. `improper_latin.py` owns the
3D cube state and `improper_search.py` owns exact-scored proper-return
annealing. Existing DP and cell-SAT remain independent scientific validators.

**Tech Stack:** CPython 3.13.9, NumPy 2.1.3, SciPy 1.15.3/HiGHS,
pytest, standard-library exact DFS/DP/SAT.

## Global Constraints

- Every stored `T(L)` is produced by the exact aggregate DP.
- Every solver or walk candidate is independently checked as a Latin square.
- A HiGHS infeasible/resource status is never a mathematical certificate.
- A zero candidate immediately enters the README certificate gate.
- Random choices use explicit `random.Random` objects and stable sorted input.
- CLIs reject existing targets and all path aliases, then exclusive-create.
- Historical Phase-1/2 artifacts remain byte-for-byte unchanged.
- The workspace has no Git repository; record review gates in
  `.superpowers/sdd/progress.md` instead of inventing commits.

---

### Task 1: Exact transversal-position enumeration

**Files:**
- Modify: `transversal_counter.py`
- Modify: `tests/test_transversal_counter.py`

**Interfaces:**
- Produces:
  `Position`,
  `iter_transversal_positions(square)`,
  `enumerate_transversal_positions(square)`.
- Consumed by Tasks 3 and 4.

- [ ] **Step 1: Write independent set-equality tests**

Add a column-permutation oracle for orders 1--6 and assert exact tuple-set
equality, not only equal counts:

```python
expected = {
    columns
    for columns in permutations(range(order))
    if len({square[r][columns[r]] for r in range(order)}) == order
}
actual = tuple(iter_transversal_positions(square))
assert set(actual) == expected
assert len(actual) == len(set(actual))
assert actual == tuple(sorted(actual))
```

Also assert the order-9 fixture has 68 results and the frozen order-11 square
has 778.

- [ ] **Step 2: Run the tests red**

Run:

```text
/opt/anaconda3/bin/python -m pytest -q tests/test_transversal_counter.py
```

Expected: import failure for the new interfaces.

- [ ] **Step 3: Implement row-ordered DFS**

Use a concrete `columns` list and two masks:

```python
def visit(row: int, used_columns: int, used_symbols: int):
    if row == order:
        yield tuple(columns)
        return
    for column in range(order):
        column_bit = 1 << column
        symbol_bit = 1 << latin[row][column]
        if used_columns & column_bit or used_symbols & symbol_bit:
            continue
        columns.append(column)
        yield from visit(
            row + 1,
            used_columns | column_bit,
            used_symbols | symbol_bit,
        )
        columns.pop()
```

Validate the input once with `require_latin`.

- [ ] **Step 4: Run focused and full tests**

Run the focused file, then the full suite.  Record timings for 68 and 778
enumerations in the task report.

---

### Task 2: Feasibility MILP and continuous blocker auxiliaries

**Files:**
- Modify: `milp_cegis.py`
- Modify: `tests/test_milp_cegis.py`

**Interfaces:**
- `build_milp(..., objective_mode="random")`
- `solve_milp_master(..., objective_mode="random")`
- Existing callers remain source-compatible.

- [ ] **Step 1: Write failing integrality and objective tests**

Assert:

```python
model = build_milp(3, ((0, 1, 2),), objective_seed=7)
assert np.all(model.integrality[:27] == 1)
assert np.all(model.integrality[27:] == 0)

feasibility = build_milp(
    3, ((0, 1, 2),), objective_seed=7,
    objective_mode="feasibility",
)
assert np.all(feasibility.objective == 0)
```

Construct a valid binary `x` solution with fractional in-range missing
variables and require successful decode.  Keep the existing rejection tests
for fractional or out-of-range `x`.

- [ ] **Step 2: Run tests red**

Expected failures: all variables are currently integral, missing variables are
currently decoded as binary, and `objective_mode` does not exist.

- [ ] **Step 3: Implement the minimal model change**

- set `integrality[:n**3] = 1` and leave the auxiliary suffix zero;
- validate `objective_mode in {"random", "feasibility"}`;
- use a zero objective for feasibility mode;
- check finite/range constraints for the full vector but binary distance only
  for the `x` prefix;
- continue validating the decoded square against every blocker.

- [ ] **Step 4: Propagate configuration and provenance**

Add `objective_mode` to solver metadata, CEGIS API configuration and CLI.
Ensure historical default behavior remains `"random"`.

- [ ] **Step 5: Run focused, brute-force blocker, and full tests**

For orders 2--4, independently verify the blocker encoding equivalence for
all reduced Latin test squares and all position permutations.

---

### Task 3: Batched all-position MILP CEGIS

**Files:**
- Create: `batch_milp_cegis.py`
- Create: `tests/test_batch_milp_cegis.py`
- Modify: `README.md`

**Interfaces:**
- Produces:
  `BatchMilpCegisResult`,
  `stable_unique_positions`,
  `select_position_batch`,
  `run_batch_milp_cegis`.
- Consumes Tasks 1--2 and existing DP/SAT/path-safety helpers.

- [ ] **Step 1: Write failing deterministic helper tests**

Cover stable deduplication and input-order-independent SHA selection:

```python
selected = select_position_batch(
    positions, limit=2, seed=19
)
assert selected == select_position_batch(
    tuple(reversed(positions)), limit=2, seed=19
)
assert len(selected) == 2
```

Reject malformed positions before any solver call.

- [ ] **Step 2: Write failing mocked-loop tests**

Inject a master sequence with known order-3/order-5 candidates.  Assert each
round:

- aggregate DP equals concrete enumeration length;
- no old blocker is a candidate transversal;
- exactly `min(fresh, batch_size, remaining_budget)` cuts are added;
- added/deferred/history fields agree;
- distinct budget, iteration, backend-limit and zero statuses;
- a nonempty old-blocker overlap raises an invariant error.

- [ ] **Step 3: Run red tests**

Expected: module import failure.

- [ ] **Step 4: Implement the loop**

Use list+set blocker storage.  Initialize from the complete enumeration of the
seed square and check `expected_initial_count`.  Rank fresh positions by:

```python
sha256(f"{selection_seed}:" + ",".join(map(str, position))).digest()
```

Then call `solve_milp_master(..., objective_mode="feasibility")`, validate,
enumerate, compare with DP, and check SAT.

- [ ] **Step 5: Implement exclusive CLI and provenance**

Required options:

```text
--initial-blocker-square
--expected-initial-count
--batch-size
--max-blockers
--max-iterations
--selection-seed
--objective-seed
--time-limit
--node-limit
--output
--best-square
```

Reject existing/aliased paths before reading the seed or calling HiGHS.

- [ ] **Step 6: Run focused and full tests**

Include a real order-3 closed loop and a one-iteration order-5 smoke.

---

### Task 4: Batched-CEGIS order-11 experiments

**Files:**
- Create: `artifacts/phase3_batch_cegis_smoke.json`
- Create: `artifacts/phase3_batch_cegis_smoke_best.txt`
- Create: `artifacts/phase3_batch_cegis_order11.json`
- Create: `artifacts/phase3_batch_cegis_order11_best.txt`
- Modify: `research_log.md`

**Interfaces:**
- Consumes Task 3.
- Produces immutable fixed-seed experiment reports.

- [ ] **Step 1: Run the smoke ladder**

Use the frozen 778 square, `batch_size=128`, `max_blockers=1500`,
`max_iterations=10`, `time_limit=60`, `node_limit=100000`, feasibility
objective.  Verify every history invariant independently.

- [ ] **Step 2: Run the formal ladder**

If smoke produces valid candidates and no implementation failure, run
`batch_size=512`, `max_blockers=5000`, `max_iterations=12`,
`time_limit=300`, `node_limit=1000000`.  Stop immediately on a zero
candidate and enter the certificate gate.

- [ ] **Step 3: Independently verify the experiment minimum**

Run `latin_verifier.py`, aggregate DP, concrete enumeration and cell-SAT.
Record blocker counts, solver stops and the exact minimum without promoting
backend status to proof.

- [ ] **Step 4: Persist research log evidence**

Record complete commands, seeds, source/input hashes, dependencies, iteration
counts, exact distributions, elapsed times and failure/limit semantics.

---

### Task 5: Jacobson--Matthews improper state

**Files:**
- Create: `improper_latin.py`
- Create: `tests/test_improper_latin.py`

**Interfaces:**
- Produces:
  `ImproperLatinState`,
  `state_from_square`,
  `state_to_square`,
  `validate_improper_state`,
  `cube_step`.
- Consumed by Task 6.

- [ ] **Step 1: Write failing state and move tests**

Cover proper round trip, exact line sums, one hand-constructed
proper-to-proper cube and one proper-to-improper cube.  Check that an explicit
inverse cube restores every tensor entry.

- [ ] **Step 2: Run red tests**

Expected: module import failure.

- [ ] **Step 3: Implement immutable flat tensor state**

Use index `(i*n + j)*n + k`.  Validation must check:

- order is positive;
- values are only `-1,0,1`;
- all three line-sum families equal one;
- either no negative entry or exactly one;
- the proper/improper positive-entry counts are `n**2` or `n**2+1`.

- [ ] **Step 4: Implement the exact checkerboard move**

For a proper state choose a zero tensor entry.  For an improper state use the
unique negative entry.  Build sorted positive candidates on the three lines,
choose independently through the supplied RNG, apply the four plus/four minus
corners, and validate the result.

- [ ] **Step 5: Run invariant stress tests**

For fixed seeds and orders 3--6, execute at least 10,000 total cube moves.
Every step must validate; every proper extraction must be Latin.

- [ ] **Step 6: Run full tests**

---

### Task 6: Exact-scored proper-return search

**Files:**
- Create: `improper_search.py`
- Create: `tests/test_improper_search.py`

**Interfaces:**
- Produces:
  `ImproperSearchResult`,
  `propose_proper_return`,
  `run_improper_search`.
- Consumes Task 5, exact DP, normalization, path-safety and provenance.

- [ ] **Step 1: Write failing proposal/search tests**

Assert fixed-seed proposals always end proper within the configured bound or
return an explicit excursion-limit status.  Every labeled candidate must be
Latin and its stored count must equal a fresh DP result.

- [ ] **Step 2: Write cross-`PYTHONHASHSEED` test**

Run a short complete order-5 search in two subprocesses and compare candidate
hashes, cube-step counts, acceptance history and minimum.

- [ ] **Step 3: Run red tests**

Expected: module import failure.

- [ ] **Step 4: Implement proper-return proposals**

Clone the current proper state, take at least one cube step, continue until
proper, normalize and return it.  Do not mutate the accepted state on
rejection.

- [ ] **Step 5: Implement exact annealing/tabu and CLI**

Exact-count every newly normalized proposal.  Record duplicates separately.
Use explicit seed, proposal count, temperature, cooling, tabu tenure and
maximum excursion.  Use exclusive-create outputs.

- [ ] **Step 6: Run focused and full tests**

---

### Task 7: Global-walk experiments and final evidence freeze

**Files:**
- Create: `artifacts/phase3_improper_order11_run*.json`
- Create: `artifacts/phase3_improper_order11_run*_best.txt`
- Modify: `README.md`
- Modify: `research_log.md`
- Recreate: `artifacts/manifest.json`

**Interfaces:**
- Consumes all Phase-3 tasks.
- Produces independently verified Phase-3 minimum and immutable evidence.

- [ ] **Step 1: Run at least four fixed-seed 778-start chains**

Each chain performs at least 2,000 exact unique proper-return evaluations
unless a zero candidate appears first.

- [ ] **Step 2: Run diversity chains**

Run fixed cyclic and fixed random-reduced starts.  Compare candidate
autocorrelation, duplicate rate and exact-count distribution; do not claim a
mixing bound.

- [ ] **Step 3: Verify the Phase-3 minimum**

Run Latin validation, aggregate DP, concrete enumeration and cell-SAT.  A zero
candidate enters the full certificate gate immediately.

- [ ] **Step 4: Review and regression**

Run task-scoped reviews, a final independent code review, full pytest and
compileall.  Fix every Critical/Important issue before freezing.

- [ ] **Step 5: Rebuild and independently validate the manifest**

Include all current sources, tests, fixtures, historical immutable artifacts
and Phase-3 outputs.  Recompute every SHA-256, set closure and embedded
provenance command.

