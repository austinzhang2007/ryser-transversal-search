# Ryser Order-11 Computational Attack Design

## Scope and success condition

The project searches for a reduced Latin square \(L\) of order 11 with exactly
zero full transversals. A low positive count is only a search result. A
counterexample claim requires all of:

1. a literal 11-by-11 square over `0..10`;
2. an independent Latin-property check;
3. an exact row-DP count equal to zero;
4. an independently encoded SAT instance reported UNSAT;
5. a machine-checkable DRAT proof for that exact DIMACS instance; and
6. hashes tying the square, DIMACS file, proof, commands, and tool versions
   together.

## Component boundaries

- `latin_verifier.py` owns parsing, validation, normalization, and the plain
  square file format. It does not count transversals.
- `transversal_counter.py` owns a small exact dynamic program. Its state is
  `(row, used_columns_mask, used_symbols_mask)` and it uses Python integers.
- `transversal_sat.py` independently maps each cell to a Boolean variable,
  emits exact-one constraints for rows, columns, and symbols, searches the CNF,
  and emits RUP additions in DRAT syntax on UNSAT. It does not import the DP.
- `latin_generators.py` owns deterministic group/construction seeds and
  randomized Latin-square generation.
- `latin_trade_search.py` owns proper two-row/two-column cycle trades,
  simulated annealing, tabu memory, exact scoring, checkpointing, and seed
  logging. Every proposed state is independently checked as Latin.
- `baseline_experiments.py` produces bounded, reproducible order-11 baseline
  measurements as JSON.
- `tests/data/` contains immutable literature and regression squares.

The initial search deliberately uses exact transversal counts at order 11:
the DP state space is small enough to keep the score scientifically
interpretable. Proxy scoring and learned trade-sequence ranking are later
optimizations and must never replace exact rescoring of accepted records.

## Symmetry policy

Independent row, column, and symbol permutations preserve both the number and
existence of transversals. Permuting the three coordinates
`(row, column, symbol)` also preserves them; transpose is one such paratopy.
Therefore reducing the first row and first column to `0..10` is safe.

Heuristic deduplication may collapse states already visited under a chosen set
of isotopies/paratopies, but it must not add structural assumptions to the
generator. Any future exhaustive search must either enumerate every main class
or accompany each symmetry-breaking constraint with a proof that every main
class has a representative satisfying it.

## Evidence flow

Input squares are parsed and validated first. The DP counter returns the exact
integer \(T(L)\). The SAT path creates its Boolean model from the literal
matrix rather than from DP state. A SAT result includes a row-to-column
permutation and is checked against the matrix. An UNSAT result includes the
DIMACS input and DRAT proof; the bundled RUP checker is a development check,
while a final counterexample must also be checked by an external proof checker.

Every randomized run records its algorithm, UTC timestamp, seed, parameters,
starting square hash, best square hash, starting and best exact counts, and
termination reason in `research_log.md` and a machine-readable JSON artifact.

## Error handling and tests

Parsers reject ragged, non-square, non-integer, and out-of-range inputs with
specific diagnostics. Validation reports duplicate/missing values by row and
column. Counters reject invalid Latin squares unless an explicit internal test
path bypasses validation.

Tests cover cyclic odd squares with transversals, the order-2 cyclic square
without a transversal, malformed and non-Latin matrices, the published
order-9 minimum example with exactly 68 transversals, the published order-11
778 example, SAT witnesses, UNSAT DRAT generation and RUP checking, invariant
normalization, and the Latin property after every enumerated trade.

