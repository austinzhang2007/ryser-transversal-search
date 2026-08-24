# Exact Trade-Beam Search Design

## Purpose

The current order-11 record square has exactly 778 transversals and is a
strict local minimum under every currently implemented proper row-, column-,
and two-symbol cycle trade.  Its best one-move neighbours have 784
transversals.  Random annealing has repeatedly left this basin without
improving the record.  The next search therefore enumerates and exactly scores
the low barrier shell instead of sampling it.

This is a finite search heuristic, not an exhaustive classification of Latin
squares and not evidence that 778 is globally minimal.

## Alternatives considered

1. Continue simulated annealing with more seeds.  This is already well tested
   and repeatedly returns to 778 or escapes to much higher-count basins.
2. Enumerate more Hamming-SAT blocker solutions.  Radius 16 has been
   completely classified and radius-17 exits descend only to the 1,400--1,500
   range so far.
3. Expand the exact low-count trade shell with a deterministic beam.  This
   directly tests whether a short non-monotone sequence crosses the shallow
   778→784 barrier and produces reusable layer-by-layer evidence.

The implementation uses option 3.

## Search semantics

The input is parsed, required to be Latin, and normalized to reduced form.
Layer zero contains only that square.  For every frontier square, the search
enumerates the complete `hybrid` move family already implemented by
`latin_trade_search.py`: proper two-row cycle unions, proper two-column cycle
unions, and proper two-symbol component unions.  Every result is normalized,
validated by the existing trade application boundary, and deduplicated by its
exact normalized square.

Previously visited normalized squares are not rescored.  Every fresh state is
scored by the exact two-mask dynamic program.  The next frontier is the
`beam_width` fresh states with the lowest `(transversal_count, square_sha256)`
key.  This ordering makes a fixed input and parameter set deterministic.
Optional worker processes may parallelize only exact scoring; they must not
change ordering or results.

An optional exact paratopy quotient is applied only while selecting the next
frontier.  A candidate is compared with already retained representatives that
have the same exact transversal count by `find_paratopism`; it is skipped when
an exact replayable witness exists.  The start and every earlier retained
frontier state are representatives.  This is safe for the search objective and
move graph because transversal count is invariant under paratopy and the full
row/column/symbol hybrid trade family is carried to itself by coordinate and
isotopy transformations.  Exact normalized-square caching remains separate
and still controls whether DP is rerun.

The result records every layer's frontier counts and hashes, generated and
fresh state totals, exact evaluation count, global best path, source hashes,
parameters, termination reason, and elapsed time.  JSON and best-square files
use the repository's exclusive-output/provenance conventions.
Each layer also records how many otherwise low-ranked candidates were rejected
by exact paratopy witnesses.

## Correctness boundary

All reported scores are exact DP counts.  A positive best count is only a
failed finite search result.  If and only if a candidate scores zero, the CLI
must independently run the Latin verifier, concrete transversal enumeration,
and cell-SAT.  It may label the candidate a counterexample only after the
existing external CNF/proof pipeline produces and checks the required
DRAT/LRAT evidence.  The beam report itself is never an UNSAT certificate.

## Tests

- reject invalid numerical parameters and invalid Latin inputs;
- demonstrate deterministic layer ordering and path reconstruction on small
  squares;
- show that global state caching prevents rescoring the start or duplicates;
- show one worker and multiple workers return identical mathematical results;
- verify exclusive CLI output and provenance hashes;
- retain the full existing regression suite.

## First experiment

Run the record square with the complete hybrid family, exact beam width 32,
and depth at least two.  Continue to deeper layers only if the preceding layer
finishes cleanly and resource use remains proportional.  Any result below 778
is independently verified before promotion; otherwise the layer minima and
failure scope are logged exactly.
