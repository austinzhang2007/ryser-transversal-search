# Ryser Phase 3: Global-Space and Batched-CEGIS Design

## Objective

Continue the order-11 counterexample search beyond the `T=778` local basin.
Every stored scientific score remains an independent exact count.  A zero
candidate is not a counterexample until the existing Latin/DP/SAT/proof gate
passes.

## Evidence behind the design

Three alternatives were evaluated.

1. **Batched exact CEGIS — primary.**  Enumerating all 778 transversal
   positions of the current record and adding them as globally valid cuts
   gives the master immediate information that the one-witness loop needed
   hundreds of iterations to learn.
2. **Jacobson--Matthews improper-Latin walk — secondary.**  The original
   1996 chain connects the proper/improper state graph.  It is therefore a
   reliable global candidate generator, although no usable rapid-mixing bound
   is known.
3. **Transversal-survival LNS — diagnostic only.**  A fixed-seed study of
   6,000 line-set alternatives and 1,000 exact scores found that killing all
   old transversals usually creates thousands of new ones.  The survival
   count is a valid lower bound but a poor optimization proxy, especially for
   five or more changed lines.

The implementation therefore develops (1) and (2).  The LNS measurements and
recommended three-/four-line subsets are retained in the research log, but
survival count must never be treated as an exact score.

## Exact transversal-position enumeration

`transversal_counter.py` will expose:

```python
Position = tuple[int, ...]

def iter_transversal_positions(
    square: Sequence[Sequence[int]],
) -> Iterator[Position]: ...

def enumerate_transversal_positions(
    square: Sequence[Sequence[int]],
) -> tuple[Position, ...]: ...
```

The iterator performs row-ordered DFS with used-column and used-symbol masks.
Columns are tried in increasing order, so output is deterministic and
lexicographic.  Every result is a column permutation whose selected symbols
are distinct.  Its cardinality must equal the independent aggregate DP.

The enumerator is intentionally simple and independent of the DP aggregation:
it stores a concrete column prefix rather than multiplicities keyed by mask
pairs.

## Batched MILP CEGIS

### Model changes

The Latin variables `x[r,c,s]` remain binary.  The blocker missing-symbol
variables may be continuous in `[0,1]`: with integral `x`, the existing
constraints

```text
missing[b,s] + x[r, blocker_b[r], s] <= 1
sum_s missing[b,s] >= 1
```

are feasible exactly when at least one symbol is absent from the selected
positions.  Decoding checks binary tolerance only on `x`, checks all variables
for finite in-range values, and independently validates the decoded Latin
square against every blocker.

`solve_milp_master` gains `objective_mode`:

- `"random"` preserves the Phase-2 seeded integer objective;
- `"feasibility"` uses the zero objective and avoids spending time proving an
  irrelevant random optimum.

The formal batched search uses feasibility mode.  Backend infeasibility remains
only a floating-point solver status, never a mathematical certificate.

### Batch loop

`batch_milp_cegis.py` will:

1. read and validate an initial blocker square;
2. enumerate all its positions and verify the expected count, initially 778;
3. maintain both a stable blocker list and a membership set;
4. solve the reduced Latin master under all current blockers;
5. validate any incumbent as Latin and blocker-satisfying;
6. compute both aggregate DP and the complete concrete position list;
7. cross-check a nonzero result with cell-SAT;
8. deterministically select up to `batch_size` fresh positions by seeded
   SHA-256 rank and append them;
9. stop on zero, iteration/budget/resource limits, or backend status.

For a valid master candidate, intersection between its transversal positions
and the existing blocker set is an invariant failure, not a duplicate to
ignore.

History records candidate hash, exact count, blockers before/after, fresh,
added and deferred counts, selection seed, solver metadata and stop reason.
CLI outputs use the repository's exclusive-create path guard.

### Experiment ladder

1. Smoke: initial 778 blockers, batch 128, cap 1,500, per-master 60 seconds.
2. Formal: batch 512, cap 5,000, feasibility objective, per-master 300 seconds.
3. Extend to 10,000 only after measuring peak memory and useful progress.

At 778 blockers the model has 9,889 variables, 95,279 constraints and 200,827
nonzeros, but only 1,331 integer variables after relaxing the auxiliaries.

## Jacobson--Matthews proper-return search

### State and cube move

`improper_latin.py` stores a flat order-`n` tensor with entries in
`{-1,0,1}`.  Every axis-parallel line sums to one.  A proper state has only
zero/one entries; an improper state has exactly one `-1`.

For a proper state, choose a zero `(i,j,k)`.  For an improper state, use its
unique negative entry.  Let `i'`, `j'`, `k'` be independently selected from
the positive entries on the three lines through `(i,j,k)`.  Apply the
checkerboard cube:

```text
+: (i,j,k), (i',j',k), (i',j,k'), (i,j',k')
-: (i',j,k), (i,j',k), (i,j,k'), (i',j',k')
```

The move preserves every line sum and leaves either a proper state or one
improper defect at the opposite corner.  All selections are made from sorted
lists through a supplied `random.Random`, so fixed seeds are reproducible.

### Search

A proposal starts from the current proper square, performs cube moves until
the next proper state, normalizes it, and exact-counts every new normalized
candidate.  Simulated annealing/tabu decides whether to adopt it; rejection
restores the current proper state.  This is a heuristic directed search, not a
claim of uniform sampling.  Multiple fixed-seed chains start from the 778
square, the cyclic square and fixed random reduced squares.

The implementation records cube steps, proper returns, duplicate normalized
states, exact evaluations, accepted states, minimum count, seeds and
termination.  There is an explicit maximum excursion length; hitting it is a
resource stop for that proposal, not evidence about connectivity.

## Testing

### Enumeration

- orders 1--6 equal an independent column-permutation oracle;
- order 9 gives 68 and the order-11 record gives 778;
- every position validates, output is unique/stable, and length equals DP.

### MILP and batch CEGIS

- fractional missing variables are accepted while nonbinary `x` is rejected;
- every blocker is independently satisfied by decoded squares;
- order-3 all-position blockers report backend infeasible without proof
  promotion;
- deterministic stable deduplication and batch selection;
- mocked multi-position rounds add exactly the permitted fresh batch;
- overlap with an existing blocker raises an invariant failure;
- all stop statuses remain distinct and provenance-complete.

### Improper walk

- proper-square tensor round trip;
- each cube move preserves all line sums and the proper/improper state class;
- hand-checked proper-to-proper and proper-to-improper moves;
- inverse cube restores the exact tensor;
- thousands of fixed-seed small-order moves preserve invariants;
- every proper return extracts a valid Latin square;
- fixed seeds reproduce hashes across `PYTHONHASHSEED`;
- every stored search label equals the independent exact DP count.

## Scientific stop gate

Only a literal order-11 square with exact count zero advances to certificate
generation.  It must pass:

1. independent Latin validation;
2. simple aggregate DP equals zero;
3. independent cell-CNF solver returns UNSAT;
4. generated DRAT/LRAT is checked internally and by an external checker;
5. all source, input, square and certificate hashes are frozen.

## Primary references

- M. T. Jacobson and P. Matthews, *Generating uniformly distributed random
  Latin squares*, Journal of Combinatorial Designs 4 (1996), 405--437,
  <https://doi.org/10.1002/(SICI)1520-6610(1996)4:6%3C405::AID-JCD3%3E3.0.CO;2-J>.
- M. Aryapoor and E. S. Mahmoodian, *On uniformly generating Latin squares*
  (2010), <https://arxiv.org/abs/1005.0121>.
- M. Kwan, *Large deviations in random Latin squares* (2022), used only for
  the current warning that rapid mixing of the Jacobson--Matthews chain is
  not known,
  <https://research-explorer.ista.ac.at/download/11186/12499/2022_BulletinMathSociety_Kwan.pdf>.
