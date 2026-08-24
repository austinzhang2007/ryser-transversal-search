# Exact Trade-Beam Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run a deterministic, exact-scored beam search over the complete implemented hybrid Latin-trade neighbourhood.

**Architecture:** A focused `latin_trade_beam.py` module reuses validated trade generation/application and the independent exact counter.  It globally deduplicates normalized squares, expands complete layers, retains the lowest exact-count frontier, records reconstructible paths, and exposes the repository's exclusive-output/provenance CLI pattern.  Worker processes may score squares in parallel but final ordering is canonical.

**Tech Stack:** CPython 3.13 standard library, existing Latin/trade/count/provenance modules, pytest.

## Global Constraints

- Every accepted score is the exact two-mask DP count.
- Fixed input and parameters produce identical mathematical results for one or multiple workers.
- Positive counts are finite-search failures, never Ryser certificates.
- A zero score triggers independent enumeration and cell-SAT; the beam JSON is not an UNSAT proof.
- Outputs are exclusive and never overwrite inputs or prior artifacts.

---

### Task 1: Deterministic layer engine

**Files:**
- Create: `latin_trade_beam.py`
- Create: `tests/test_latin_trade_beam.py`

**Interfaces:**
- Consumes: `enumerate_hybrid_trades(square)`, `apply_trade(square, trade)`, `count_transversals(square)`.
- Produces: `BeamEntry`, `BeamLayer`, `BeamSearchResult`, and `run_trade_beam(square, *, depth, beam_width, workers=1, deduplicate_paratopies=False)`.

- [x] **Step 1: Write failing validation and deterministic-layer tests**

```python
def test_trade_beam_rejects_invalid_parameters():
    with pytest.raises(ValueError, match="depth"):
        run_trade_beam(CYCLIC_4, depth=-1, beam_width=1)
    with pytest.raises(ValueError, match="beam_width"):
        run_trade_beam(CYCLIC_4, depth=1, beam_width=0)

def test_trade_beam_is_deterministic_and_reconstructs_path():
    first = run_trade_beam(TEST_SQUARE, depth=2, beam_width=4)
    second = run_trade_beam(TEST_SQUARE, depth=2, beam_width=4)
    assert first.layers == second.layers
    assert first.best_path == second.best_path
    assert first.exact_evaluations == len(first.visited_counts) - 1
```

- [x] **Step 2: Run the focused tests and observe import/API failures**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_latin_trade_beam.py`

Expected: FAIL because `latin_trade_beam` does not exist.

- [x] **Step 3: Implement minimal validated expansion and path tracking**

Use frozen dataclasses. Normalize the start, seed `visited_counts` with its exact count, enumerate every hybrid move from each frontier state, deduplicate exact normalized squares before counting, sort fresh states by `(count, square_sha256)`, and retain at most `beam_width`. Store each retained state's parent digest and generating `Trade`; reconstruct the global best path from those records.

When `deduplicate_paratopies=True`, compare a candidate only with retained
representatives having the same exact count. Retain it only if every exact
`find_paratopism` call returns `None`; seed representatives with the start and
carry retained representatives across layers. Record per-layer rejection
counts.

- [x] **Step 4: Run focused tests**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_latin_trade_beam.py`

Expected: PASS.

### Task 2: Parallel scoring and auditable CLI

**Files:**
- Modify: `latin_trade_beam.py`
- Modify: `tests/test_latin_trade_beam.py`

**Interfaces:**
- Produces: `main(argv=None) -> int`, JSON schema `ryser-latin-trade-beam-v1`.

- [x] **Step 1: Write failing worker-equivalence and CLI tests**

```python
def test_worker_count_does_not_change_result():
    serial = run_trade_beam(TEST_SQUARE, depth=2, beam_width=4, workers=1)
    parallel = run_trade_beam(TEST_SQUARE, depth=2, beam_width=4, workers=2)
    assert serial.mathematical_payload() == parallel.mathematical_payload()

def test_cli_writes_exclusive_audited_outputs(tmp_path):
    assert main([str(INPUT), "--depth", "1", "--beam-width", "4",
                 "--workers", "1", "--output", str(report),
                 "--best-square", str(best)]) == 0
    payload = json.loads(report.read_text())
    assert payload["schema"] == "ryser-latin-trade-beam-v1"
    assert payload["provenance"]["inputs"]
    repeated = [str(INPUT), "--depth", "1", "--beam-width", "4",
                "--workers", "1", "--output", str(report),
                "--best-square", str(best)]
    assert main(repeated) == 2
```

- [x] **Step 2: Verify failures**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_latin_trade_beam.py`

Expected: FAIL on missing worker and CLI behavior.

- [x] **Step 3: Implement canonical parallel scoring and CLI**

Use `ProcessPoolExecutor.map(count_transversals, ordered_squares)` only when `workers > 1`; zip results back to the pre-sorted squares and apply the same final `(count, sha256)` ordering. Validate exact integer parameters. Use `preflight_new_outputs`, `write_text_exclusive`, `build_provenance`, `format_square`, and source/input hashes following `latin_trade_search.py`.

- [x] **Step 4: Run focused and full tests**

Run: `/opt/anaconda3/bin/python -m pytest -q tests/test_latin_trade_beam.py`

Run: `/opt/anaconda3/bin/python -m pytest -q`

Expected: all tests PASS; the existing two HiGHS warnings may remain.

### Task 3: Record-square experiment and independent audit

**Files:**
- Create via CLI: `artifacts/phase6_trade_beam_w32_d2.json`
- Create via CLI: `artifacts/phase6_trade_beam_w32_d2_best.txt`
- Modify: `research_log.md`

**Interfaces:**
- Consumes: `artifacts/best_order11.txt`.
- Produces: exact layer minima, state/evaluation totals, best path, and an independently checked best square.

- [x] **Step 1: Run the exact search**

Run: `/opt/anaconda3/bin/python -B latin_trade_beam.py artifacts/best_order11.txt --depth 2 --beam-width 32 --workers 4 --deduplicate-paratopies --output artifacts/phase6_trade_beam_w32_d2_paratopy.json --best-square artifacts/phase6_trade_beam_w32_d2_paratopy_best.txt`

- [x] **Step 2: Independently verify the reported best**

Run: `/opt/anaconda3/bin/python -B latin_verifier.py artifacts/phase6_trade_beam_w32_d2_best.txt`

Run: `/opt/anaconda3/bin/python -B transversal_counter.py --json artifacts/phase6_trade_beam_w32_d2_best.txt`

Run: `/opt/anaconda3/bin/python -B transversal_sat.py --json artifacts/phase6_trade_beam_w32_d2_best.txt`

Expected: Latin and DP count equal the report; SAT for every positive count. If the count is zero, additionally enumerate all positions and invoke the external proof gate before any counterexample claim.

- [x] **Step 3: Log exact scope and result**

Append the command, source/output hashes, layer minima, generated/fresh/evaluated totals, best path, independent verification, and the explicit statement that a positive result is not a counterexample to `research_log.md`.

- [x] **Step 4: Final regression**

Run: `/opt/anaconda3/bin/python -m pytest -q`

Run: `/opt/anaconda3/bin/python -m py_compile *.py tests/*.py`

Expected: all tests and compilation PASS.
