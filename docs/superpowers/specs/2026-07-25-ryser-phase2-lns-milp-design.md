# Ryser Order-11 Phase 2: Multi-line LNS and MILP CEGIS

## Objective

Continue the order-11 counterexample search after the published `T=778`
square proved to be a strict local minimum in its complete 364-move
two-line cycle/composite-cycle neighborhood.

Phase 2 must:

1. leave that neighborhood through proper trades involving 3--5 rows or
   columns;
2. use learned proxy ranking to spend exact counts on the most promising
   candidates while retaining explicit exploration;
3. add an independently formulated MILP master to the existing exact
   backtracking CEGIS prototype;
4. verify every reported minimum with the simple row-mask DP and independent
   cell-SAT checker.

This is a heuristic search plus exact candidate verification. It is not an
exhaustive enumeration of order-11 main classes.

## Approaches Considered

### 1. Improper-Latin Markov chain

Jacobson--Matthews-style improper moves have excellent mobility, but the
implementation must maintain and repair signed multiplicities. A subtle
repair bug could contaminate the search, and intermediate states cannot be
scored by the current exact counter. This remains a later diversification
option.

### 2. Exact multi-line subarray completion

Choose `k` rows. In each column, preserve the multiset of the `k` symbols
currently present, but solve a new `k × n` assignment in which every chosen
row again contains every symbol exactly once. Replacing the chosen rows with
any alternative completion is a proper Latin bitrade. Transposing gives the
same operation on columns.

This is the selected Phase-2 local-search move because every emitted state is
Latin by construction, it strictly generalizes two-row cycle trades, and a
small exact-cover backtracking solver can generate many alternatives quickly.

### 3. One-hot MILP master

Use SciPy/HiGHS with binary `x[r,c,s]` variables and exact-one cell,
row-symbol, and column-symbol constraints. For each CEGIS position blocker
`pi`, introduce binary `missing[pi,s]` variables. The constraints

```text
missing[pi,s] + x[r,pi(r),s] <= 1
sum_s missing[pi,s] >= 1
```

say that at least one symbol is absent from the selected positions, which is
equivalent to those `n` symbols not being all distinct. This is the selected
second CEGIS master. HiGHS is only a candidate generator; a zero-transversal
candidate still requires DP zero, cell-CNF UNSAT, and an independently checked
proof.

## Architecture

### `latin_lns.py`

- `LineSetMove(orientation, lines, anchor, replacement)`
- `generate_line_set_completions(square, orientation, lines, rng, limit,
  max_nodes)`
- `apply_line_set_move(square, move)`
- `TransversalPrefixCache(square, changed_rows).count(candidate)`
- cheap structural features: Hamming distance, intercalate count, line-cycle
  signature, and bounded-depth partial-transversal counts.

The generator fixes one anchor position per selected line to eliminate global
line permutations, rejects the original normalized square, and deduplicates
normalized outputs by SHA-256.

The prefix cache reorders unchanged rows before changed rows, computes the DP
layer for the unchanged prefix once, and finishes the exact DP separately for
each replacement. It must agree bit-for-bit with
`transversal_counter.count_transversals`.

### `patternboost_search.py`

Each step:

1. choose a row/column subset of size 3--5;
2. generate a pool of exact Latin alternatives;
3. compute cheap features for all alternatives;
4. until 32 labeled candidates exist, exact-score a deterministic exploration
   sample;
5. afterwards fit a deterministic
   `sklearn.ensemble.GradientBoostingRegressor` and exact-score the best
   predicted candidates plus one random exploration candidate;
6. accept by simulated annealing with tabu hashes;
7. periodically run two-line cycle-trade intensification from the current
   accepted high-order state, so the inner search explores the basin that the
   outer annealer actually occupies.

Model predictions never enter the scientific result. Stored `T(L)` values are
always produced by the exact counter. Every run records seeds, dependency
versions, labeled examples, accepted moves, exact evaluations, and hashes.

### `milp_cegis.py`

- build the reduced order-`n` one-hot MILP for an immutable blocker sequence;
- random integer objectives diversify successive feasible solutions;
- call the existing cell-SAT checker for a witness;
- append that witness position permutation as a blocker;
- record solver status, node count if exposed, objective seed, exact
  transversal count, and candidate hash.

`infeasible` from floating-point MILP is recorded as a backend result, not as
a proof of Ryser's conjecture or of any exhaustive subproblem. Only a found
candidate is scientifically consumed.

## Correctness and Symmetry

- Every line-set move is checked by `validate_latin` after application.
- Row, column, symbol permutations and transposition are used only for
  normalization and deduplication; no heuristic restriction is treated as an
  exhaustive symmetry break.
- The LNS generator may miss moves because of node or candidate limits. Such
  limits are explicit in every report.
- The MILP fixes the first row and first column to `0..n-1`, a safe isotopy
  normalization.
- A positive count is only a low-transversal candidate.
- A claimed counterexample requires the existing certificate gate in
  `README.md`.

## Testing

1. Orders 3--7: every generated row and column move remains Latin.
2. For `k=2`, generated moves are consistent with proper cycle trades.
3. Prefix-cached counts equal the independent full DP on random candidates.
4. Fixed seeds reproduce candidate hashes under several `PYTHONHASHSEED`
   values.
5. PatternBoost always retains an exploration candidate and never reports a
   predicted value as exact.
6. MILP solutions are reduced Latin squares satisfying every blocker.
7. For the unique reduced order-3 square, blocking all three independently
   enumerated transversal positions makes the MILP master infeasible.
8. On orders 3 and 5, MILP CEGIS witnesses agree with DP and cell-SAT.

## Phase-2 Experiment Budget

- Feasibility gate: scan at least 100 high-order alternatives from the
  published 778 square.
- Search: at least four fixed-seed basin-hopping runs, totaling at least
  2,000 exact candidate evaluations unless a zero candidate is found first.
- Exact route: run MILP CEGIS until 300 blockers, backend infeasibility, or a
  documented resource limit.
- Re-run the simple DP and independent SAT checker on the phase minimum.
- Append all results, seeds, failure modes, and unimplemented backends to
  `research_log.md`, then rebuild `artifacts/manifest.json`.

## Scope Boundaries

- CP-SAT, PySAT, and QBF packages are unavailable in the current environment;
  Phase 2 records that fact and does not simulate a comparison.
- Genetic population crossover is deferred because a safe Latin-preserving
  crossover reduces to the same exact subarray-completion primitive; Phase 2
  first establishes that primitive and its learned ranking.
- No external proof checker is installed. If `T=0` appears, installing or
  invoking an external DRAT/LRAT checker becomes an immediate blocking gate.
