# Ryser Phase 4 SAT-CEGIS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run an exact Boolean CEGIS master that scales the
order-11 transversal blocker set beyond the 5,000-blocker MILP experiment.

**Architecture:** `sat_master.py` deterministically encodes reduced Latin
squares and missing-symbol position blockers for the installed
`pycosat`/PicoSAT backend. `sat_batch_cegis.py` owns the independently checked
cut-generation loop and evidence-safe CLI. Existing DP, concrete enumeration,
and cell-SAT remain separate scientific validators.

**Tech Stack:** CPython 3.13.9, pycosat 0.6.6/PicoSAT, pytest, standard
library, existing Latin/DP/SAT modules.

## Global Constraints

- Every stored `T(L)` is produced by the exact aggregate DP.
- Every candidate's concrete enumeration length equals its aggregate count.
- Every nonzero candidate has an independently validated cell-SAT witness.
- A zero candidate immediately enters the five-part certificate gate.
- PicoSAT `UNSAT` or `UNKNOWN` is never a mathematical certificate.
- Master squares are reduced; position blockers are exact permutations.
- Clause, blocker, and selection order never depends on Python set/hash order.
- Input bytes and source hashes are frozen before the first solve.
- CLI outputs are fully staged, exclusively published, and rollback never
  deletes an unowned directory entry.
- Historical artifacts remain byte-for-byte unchanged.
- The workspace has no Git repository; use `.superpowers/sdd/progress.md`
  instead of inventing commits.

---

### Task 1: Deterministic reduced-Latin SAT master

**Files:**
- Create: `sat_master.py`
- Create: `tests/test_sat_master.py`
- Create: `.superpowers/sdd/phase4-task-1-report.md`

**Interfaces:**
- Produces:
  `Clause`, `Position`, `SatMasterCNF`, `SatMasterSolveResult`,
  `cell_variable`, `build_latin_base_cnf`, `append_position_blocker`,
  `build_sat_master_cnf`, `decode_latin_model`, `solve_sat_master`.
- Consumes: `latin_verifier.require_latin`, installed `pycosat`.

- [ ] **Step 1: Write the complete import/index/type RED**

Add tests that import the public API, then exhaustively assert for orders 1–5:

```python
variables = {
    cell_variable(n, row, column, symbol)
    for row in range(n)
    for column in range(n)
    for symbol in range(n)
}
assert variables == set(range(1, n**3 + 1))
```

Reject boolean/non-integer/non-positive orders and boolean/out-of-range
coordinates.  Run:

```text
python -m pytest -q tests/test_sat_master.py
```

Expected: collection failure because `sat_master` does not exist.

- [ ] **Step 2: Implement base CNF construction**

Use:

```python
def exactly_one(variables: tuple[int, ...]) -> list[Clause]:
    return [variables, *[
        (-left, -right)
        for left, right in combinations(variables, 2)
    ]]
```

Emit cell, row-symbol, and column-symbol families in that order, with every
loop lexicographic.  Append stable unique reduction units:

```python
(cell_variable(n, 0, column, column),)
(cell_variable(n, row, 0, row),)
```

For order 11 assert `base_variables=1331`,
`base_clauses=20349`: `3*121*56 + 21`.

- [ ] **Step 3: Write blocker semantics RED**

For each order 2–5 reduced Latin fixture and each column permutation, add unit
clauses fixing every cell symbol.  Require:

```python
pycosat.solve(fixed_clauses) == "UNSAT"
```

iff that position is a transversal.  Also inspect a SAT model and require each
auxiliary `m_s` is true exactly when symbol `s` is missing.

- [ ] **Step 4: Implement the exact blocker**

Normalize a position to a tuple and require it equals a permutation of
`range(n)`.  Starting at `next_variable`, allocate one `m_s` per symbol and
append:

```python
(-missing, -cell_variable(n, row, position[row], symbol))
```

for every row, then:

```python
(missing, *selected_symbol_variables)
```

and finally all missing variables in one clause.  Return the next unused
variable.  For every order-11 blocker assert exactly 11 variables, 133
clauses, and 385 literal occurrences were added.

- [ ] **Step 5: Implement strict model decoding**

Require a non-string sequence of exact nonzero integer literals, reject
booleans, duplicate variable assignments, variables above `num_variables`,
and missing assignments for any base variable.  Extract one positive symbol
per cell, then:

```python
square = require_latin(rows)
assert square[0] == tuple(range(n))
assert tuple(row[0] for row in square) == tuple(range(n))
```

Independently reject a decoded square satisfying any blocked position.

- [ ] **Step 6: Implement bounded PicoSAT solving**

```python
raw = pycosat.solve(
    cnf.clauses,
    vars=cnf.num_variables,
    **({} if prop_limit is None else {"prop_limit": prop_limit}),
)
```

Map list/`"UNSAT"`/`"UNKNOWN"` to exact statuses.  Validate
`prop_limit` as a positive exact integer or `None`.  Store solve time,
variable/clause/blocker counts, backend/version, decoded square, and an
explicit false proof flag.  Do not catch or reinterpret malformed SAT models.

- [ ] **Step 7: Run brute-force, focused, and full GREEN**

Run the complete blocker oracle for orders 2–5, enumerate all base-CNF models
for orders 1–4 and compare decoded square sets with an independent reduced
Latin oracle, then:

```text
python -m pytest -q tests/test_sat_master.py
python -m pytest -q -p no:cacheprovider
python -m py_compile sat_master.py tests/test_sat_master.py
```

Record counts/timings and self-review in the task report.

---

### Task 2: Exact batched SAT-CEGIS loop

**Files:**
- Create: `sat_batch_cegis.py`
- Create: `tests/test_sat_batch_cegis.py`
- Modify: `README.md`
- Create: `.superpowers/sdd/phase4-task-2-report.md`

**Interfaces:**
- Produces:
  `SatBatchCegisResult`, `stable_unique_positions`,
  `select_position_batch`, `run_sat_batch_cegis`.
- Consumes: Task 1, aggregate DP, concrete positions, cell-SAT, Latin
  validation, provenance and exclusive path helpers.

- [ ] **Step 1: Write strict deterministic helper RED**

Require non-string outer/inner sequences, exact integer permutation entries,
stable first-occurrence deduplication, and input-order-independent SHA ranking:

```python
rank = sha256(
    f"{selection_seed}:" +
    ",".join(map(str, position))
).digest()
```

Cross-check the selected set and order against
`batch_milp_cegis.select_position_batch` in tests only; production must not
import SciPy/MILP.

- [ ] **Step 2: Write mocked loop RED**

Inject a master sequence containing known order-3/order-5 squares and backend
statuses.  Each candidate must satisfy:

```text
require_latin and reduced
aggregate DP == len(concrete positions)
cell-SAT SAT iff count > 0
cell-SAT witness is one enumerated position
old blocker overlap == empty
```

Assert exact batch/budget arithmetic and status precedence:

```text
ZERO_FOUND
BACKEND_UNSAT
BACKEND_UNKNOWN
BLOCKER_LIMIT
ITERATION_LIMIT
```

All backend statuses carry
`is_mathematical_certificate=false`.

- [ ] **Step 3: Implement the bounded loop**

Initialize with the complete seed enumeration and require
`expected_initial_count`.  Keep list+set blockers.  Each round calls
`solve_sat_master`, validates the candidate and independent evidence, records
the best even when it is not an improvement over the frozen historical 778,
adds:

```python
min(fresh_count, batch_size, max_blockers - blocker_count)
```

SHA-ranked fresh positions, then applies the stop precedence above.

- [ ] **Step 4: Implement frozen provenance and paired publication**

Required CLI:

```text
--initial-blocker-square
--expected-initial-count
--batch-size
--max-blockers
--max-iterations
--selection-seed
--prop-limit
--output
--best-square
```

Read input bytes once.  Freeze input/source hashes before the first master
build.  Reproduce the reviewed `improper_search.py` publication protocol:
private same-parent stages, complete writes before publication, exclusive
hard links, atomic quarantine rollback, foreign restoration, and preserved
recovery on restore collision.

- [ ] **Step 5: Add exhaustive evidence-safety tests**

Cover existing/aliased paths, partial first/second stage writes, first-publish
rollback, pre- and post-identity foreign replacement, restore collision,
input/source mutation during solve, exact API/CLI command provenance, finite
JSON, embedded/text best equality, and no SAT/MILP proof overclaim.

- [ ] **Step 6: Run real small-order and regression GREEN**

Run a closed order-3 CEGIS and one order-5 bounded round, then:

```text
python -m pytest -q tests/test_sat_batch_cegis.py
python -m pytest -q -p no:cacheprovider
python -m py_compile sat_batch_cegis.py tests/test_sat_batch_cegis.py
```

Update README with tool usage and exact non-proof semantics.

---

### Task 3: Order-11 SAT-CEGIS experiment ladder

**Files:**
- Create: `artifacts/phase4_sat_cegis_smoke.json`
- Create: `artifacts/phase4_sat_cegis_smoke_best.txt`
- Create: `artifacts/phase4_sat_cegis_20k.json`
- Create: `artifacts/phase4_sat_cegis_20k_best.txt`
- Conditionally create: `artifacts/phase4_sat_cegis_50k.json`
- Conditionally create: `artifacts/phase4_sat_cegis_50k_best.txt`
- Modify: `research_log.md`
- Create: `.superpowers/sdd/phase4-task-3-report.md`

**Interfaces:**
- Consumes Tasks 1–2.
- Produces immutable fixed-seed experiment evidence.

- [ ] **Step 1: Benchmark the frozen 778 master**

Build but do not solve models at blocker counts 778, 5,000, 20,000 and 50,000.
Record exact variables, clauses, literal occurrences, build time, peak RSS
where available, and serialized DIMACS byte estimate.  Abort escalation if a
bounded build violates available memory.

- [ ] **Step 2: Run the reviewed smoke**

Use all 778 initial blockers, batch 512, blocker cap 5,000, five iterations,
selection seed `2026080101`, and a measured propagation limit selected before
the run.  Verify every invariant independently.  A zero immediately enters
the certificate gate.

- [ ] **Step 3: Run 20,000 blockers**

If smoke produces validated candidates and no implementation/resource
failure, use batch 2,048, cap 20,000, at most 12 iterations, selection seed
`2026080111`, and the frozen propagation limit.  Never overwrite the smoke.

- [ ] **Step 4: Conditionally run 50,000 blockers**

Run only if the 20k report shows productive SAT candidates, bounded memory,
and no repeated immediate `UNKNOWN`.  Use batch 4,096, cap 50,000, at most 16
iterations, selection seed `2026080121`.  Otherwise record the exact stopping
evidence.

- [ ] **Step 5: Freeze evidence**

Independently verify every best square with Latin, DP, concrete enumeration,
and cell-SAT.  Record commands, versions, all source/input/output hashes,
CNF sizes, backend statuses, per-round exact counts, overlaps, elapsed time,
peak memory, and explicit non-certificate semantics in report/log.

---

### Task 4: Proof-logging backend gate

**Files:**
- Create after an available solver is selected:
  `external_sat_backend.py`
- Create: `tests/test_external_sat_backend.py`
- Create: `.superpowers/sdd/phase4-task-4-report.md`

**Interfaces:**
- Consumes the exact Task-1 CNF.
- Produces versioned external SAT/UNSAT execution and proof-check metadata.

- [ ] **Step 1: Inventory authoritative solver sources**

Use only an official CaDiCaL or Kissat release and its official checker or a
well-established independent DRAT/LRAT checker.  Record release URL, source
archive SHA-256, compiler, flags, and binary SHA-256.  Do not treat a package
manager label as provenance.

- [ ] **Step 2: Test SAT model and UNSAT proof replay**

On small CNFs, require SAT models to satisfy every clause and UNSAT traces to
pass the independent checker.  Corrupt one proof byte and require rejection.

- [ ] **Step 3: Integrate without weakening PicoSAT independence**

Keep the Task-1 encoder backend-neutral.  A final master proof is generated
from a freshly serialized frozen CNF, not an incremental internal state.
Backend failure, timeout, or unchecked UNSAT remains non-proof.

- [ ] **Step 4: Run focused/full review**

No theorem claim is permitted until source/binary/CNF/proof hashes and an
independent checker result are frozen.
