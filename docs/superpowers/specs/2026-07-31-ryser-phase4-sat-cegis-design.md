# Ryser Phase 4 SAT-CEGIS Design

**Date:** 2026-07-31  
**Status:** approved for autonomous execution under the standing instruction
to continue without implementation questions

## Objective

Replace the floating-point MILP master with an exact Boolean master that can
carry tens of thousands of transversal-position blockers.  Use the already
independent aggregate DP, concrete enumerator, and cell-SAT checker as the
candidate gate.  The first implementation uses the installed
`pycosat 0.6.6`/PicoSAT binding as a candidate generator.  Its `UNSAT` or
`UNKNOWN` status is not a mathematical certificate.

The primary success condition is a reduced order-11 Latin square whose fresh
aggregate count and concrete enumeration are both zero and whose fixed-square
cell CNF is independently UNSAT.  The secondary success condition is an
order-11 master UNSAT result with an externally checkable proof trace from a
later proof-logging backend; that would settle the order-11 window, not the
full all-odd-orders conjecture.

## Considered approaches

### 1. Deterministic PicoSAT rebuild CEGIS — selected first

Rebuild a complete CNF from the current blocker set each round and solve with
the installed `pycosat`.  This has no incremental clause API or proof logging,
but it is dependency-free in the current environment, exact at the Boolean
level, easy to test against brute force, and sufficient to measure whether
the compact blocker encoding scales beyond the 5,000-blocker MILP run.

### 2. Incremental proof-logging CaDiCaL/Kissat — selected second

Use an external maintained solver with assumptions/incremental clauses for
search and a fresh non-incremental proof-logging replay for any final UNSAT
claim.  This is the preferred high-scale and proof route, but no such binary
is currently installed.  It follows only after the CNF and candidate loop are
validated independently; obtaining a binary must preserve its version,
source checksum, build command, and proof checker.

### 3. One-shot QBF

Encode `exists Latin L, forall position permutations pi, pi is not a
transversal of L`.  This expresses the target directly but needs a QBF solver
and certificate pipeline that are absent, while the universal permutation
domain is expensive.  It remains a comparison experiment, not the first
implementation.

## Exact master encoding

For order `n`, use one positive integer variable

```text
x(r,c,s) = 1 + (r*n+c)*n+s
```

for each cell-symbol triple.  Add pairwise exactly-one clauses for:

- every cell over its `n` symbols;
- every row-symbol pair over its `n` columns;
- every column-symbol pair over its `n` rows.

For each exactly-one family, emit the positive at-least-one clause followed by
all binary negative at-most-one clauses in lexicographic pair order.  Add unit
clauses `x(0,c,c)` and `x(r,0,r)` to restrict the master to reduced squares.
The duplicated `(0,0,0)` unit is removed by stable clause deduplication.

For each blocked column permutation
`p=(p[0],...,p[n-1])`, allocate `n` fresh variables `m(p,s)`.  Their intended
meaning is that symbol `s` is missing from the selected cells
`(r,p[r])`.  Encode the full equivalence

```text
m(p,s) <-> AND_r NOT x(r,p[r],s)
```

with:

```text
(-m(p,s), -x(r,p[r],s))              for every r
( m(p,s),  x(0,p[0],s), ..., x(n-1,p[n-1],s))
```

and add:

```text
(m(p,0), ..., m(p,n-1))
```

Because `p` already chooses one cell in each row and column and the selected
symbols lie in an `n`-symbol alphabet, the selected symbols are all distinct
iff no symbol is missing.  Therefore the last clause is exactly the blocker
“these positions may not form a transversal.”

One order-11 blocker uses 11 auxiliary variables, 133 clauses, and 385
literal occurrences.  The 778 initial blockers therefore use 8,558
auxiliaries and 103,474 clauses in addition to the Latin base.  At 50,000
blockers the encoding uses 551,331 variables and about 6.65 million blocker
clauses, large but materially more compact in integral search structure than
the MILP formulation.

## Component boundaries

### `sat_master.py`

Owns only deterministic CNF construction and model decoding:

- `SatMasterCNF`
- `cell_variable`
- `build_latin_base_cnf`
- `append_position_blocker`
- `build_sat_master_cnf`
- `decode_latin_model`
- `solve_sat_master`

It validates all orders, positions, clauses, model types, and resource limits.
It calls `pycosat.solve` with explicit `vars` and optional `prop_limit`.
`SAT`, `UNSAT`, and `UNKNOWN` are backend statuses only.  A decoded model must
independently pass `require_latin`, the reduced check, and every blocker.

### `sat_batch_cegis.py`

Owns the bounded exact loop:

1. validate the frozen reduced seed;
2. enumerate all seed transversals and require the expected 778;
3. keep a stable list and set of blockers;
4. rebuild and solve the exact master;
5. validate/decode the candidate;
6. independently compute aggregate DP, concrete positions, and cell-SAT;
7. require all three views to agree;
8. require zero overlap with every old blocker;
9. add a deterministic SHA-ranked batch of fresh positions;
10. stop on zero, backend status, blocker budget, or iteration budget with
    exact precedence.

The loop reuses the reviewed selection rule and status semantics from
`batch_milp_cegis.py`, without importing SciPy or trusting MILP output.

### Fixed-square certificate gate

No search result is a counterexample until:

- the text square is a valid reduced order-11 Latin square;
- simple aggregate DP returns zero;
- independent concrete enumeration is empty;
- independent fixed-square cell-SAT returns UNSAT;
- an external proof-logging solver emits a proof for the frozen CNF;
- a separately obtained checker validates that proof.

## Determinism, provenance, and output safety

- Every position is an exact tuple of non-boolean integers in range and a
  permutation of `0..n-1`.
- Clauses and blockers have deterministic order independent of set/hash
  iteration.
- The only randomized operation is SHA-256 ranking with explicit integer
  seeds.
- Input bytes and source hashes are frozen before the first solve.
- CLI targets are preflighted for existence and aliases before reading input
  or solving.
- Paired JSON/square publication uses the reviewed private-stage,
  exclusive-hardlink, atomic-quarantine mechanism from
  `improper_search.py`, factored into a shared utility only if tests prove
  byte-for-byte behavior remains unchanged.
- JSON rejects NaN/Infinity and contains exact replay commands, versions,
  source/input hashes, configuration, clause/variable counts, per-round
  backend statistics, DP/enumeration/SAT evidence, and non-certificate flags.

## Tests

1. Variable indexing is bijective for orders 1–5.
2. Base-CNF models equal the reduced Latin squares obtained by brute force for
   orders 1–4.
3. For every reduced Latin test square of orders 2–5 and every position
   permutation, the blocker CNF is satisfiable by that fixed square iff the
   position is not a transversal.
4. Auxiliary variables are checked against their missing-symbol semantics,
   not merely left existential.
5. Decoding rejects missing, duplicate, non-integer, boolean, out-of-range,
   and contradictory model literals.
6. Mocked CEGIS rounds verify blocker arithmetic, exact-count agreement,
   overlap rejection, zero precedence, and all limit statuses.
7. A real order-3 closed master and a real order-5 bounded smoke pass.
8. Cross-`PYTHONHASHSEED` runs produce identical blocker order, candidate
   hashes, and history.
9. CLI tests cover every existing/aliased target, partial stage writes,
   publish races, provenance freeze, exact replay command, and finite JSON.
10. No `UNSAT`/`UNKNOWN` backend status is labeled a proof.

## First experiment ladder

After task review:

1. frozen-778 smoke with all 778 initial blockers, batch 512, at most 5,000
   blockers, five iterations, and an explicit propagation limit;
2. if every invariant passes, a 20,000-blocker run;
3. if PicoSAT remains productive, a 50,000-blocker run;
4. stop immediately on zero and enter the certificate gate;
5. if PicoSAT returns `UNSAT`, freeze CNF and candidate history but call it
   only an unproved backend result until external DRAT/LRAT validation.

## Non-claims

Finite SAT-CEGIS search does not prove or disprove Ryser.  PicoSAT `UNSAT`
without an independently checked proof is not a theorem.  Failure to improve
778 is not evidence of a positive lower bound.  Reduced-square symmetry is
safe for existence, but no experiment is described as enumerating isotopy or
paratopy classes.
