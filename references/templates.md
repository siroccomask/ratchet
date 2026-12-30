# Ratchet Templates & Domain Guide (`ratchet init`)

Load during `ratchet init` for starter files, or during `ratchet beat` for the
blind judge and diff audit prompts.

## Adapting vectors to any domain

Pick the 3–7 Guardrails, 1–3 Outcome specs, and 0–3 Horizon Bounties that
capture what matters in this project. Never copy metrics from another domain:

| Domain | Example Quantitative Vectors | Example Outcome Spec Artifacts (`$RATCHET_OUT`) |
| :--- | :--- | :--- |
| CLI / Coding Tool | `cold_ms ↓`, `ttfb_ms ↓`, `peak_rss_mb ↓`, `output_bytes ↓`, `closure_mb ↓`, `schema_bytes ↓` | Split `STDOUT`/`STDERR` probes (escaping `\x1b` leaks in pipes) for 1-retry error recovery; headless VT cell-grids (`tmux`/`pyte`/`vt` at small and wide sizes) for TUI craft |
| Library / Compiler / Core | `throughput_ops_s ↑`, `p99_us ↓`, `alloc_count ↓`, `peak_rss_mb ↓`, `build_ms ↓` | Compiler/API diagnostics on realistic broken inputs; public API call-site snapshots across 3 canonical tasks |
| Web App / UI / Game | `bundle_kb ↓`, `tti_ms ↓`, `frame_p99_ms ↓`, `idle_mem_mb ↓`, `a11y_score ↑` | Rendered viewport captures (narrow and wide) under realistic data density; interaction traces and error states |
| Data / Agent / ML Pipeline | `wall_ms ↓`, `val_loss ↓`, `token_cost ↓`, `peak_rss_mb ↓`, `retries_per_task ↓` | End-to-end output artifacts on seeded inputs; fault-recovery traces under injected upstream failures |

## Calibrating English spec language

Use `[Boundary probe class] -> [Observable outcome] -> [Anti-pattern constraint] (Artifact: $RATCHET_OUT/<file>)`. Put binary invariants (exact outputs, crash/signal safety, zero orphan processes) in `bench --check` (Floor) so blind judges compare real craft gradients:

| Vector | Too Vague | Too Rigid | Ratchet-Grade (`Boundary -> Outcome -> Constraint + Artifact`) |
| :--- | :--- | :--- | :--- |
| Diagnostics | "Errors should be helpful." | "`parse()` raises `Err[E04]` on line 42." | `Varied invalid-usage and malformed-input probes` -> `states exact cause, offending input, and closest runnable fix for 1-retry recovery` -> `concise, zero raw panics or internal symbols, without dropping actionable context` (`$RATCHET_OUT/diagnostics.txt`) |
| Signal density | "Output should be clean." | "Truncate stdout to 200 chars in `fmt.py`." | `Large seeded query in non-interactive mode` -> `parseable output with bounded preview, exact totals, and continuation hint` -> `no unbounded dumps and no silent truncation` (`$RATCHET_OUT/query.txt`) |
| Visual / UX craft | "UI looks modern and polished." | "3-column flexbox with 1px border." | `Rendered snapshots at small and wide viewports under realistic load` -> `clear hierarchy, obvious focus/affordances, and scannable density` -> `zero clipped headers and no cheating by stripping useful columns or state` (`$RATCHET_OUT/views.txt`) |
| Performance | "Keep it fast." | "Add an LRU cache of size 1024." | `Cold execution on a seeded temp fixture (interleaved pairs, optional goal <= 25ms)` -> `lower latency while holding Floor + memory + footprint Guardrails` (`primary_ms ↓`) |

---

## Contract templates

### 1. `./ratchet.build` (unfrozen build adapter, `chmod +x ratchet.build`)
Runs inside each clean worktree (receiving `RATCHET_SOURCE_REPO` if sharing a
read-only package cache). Compiles and runs internal unit tests in whatever
language the branch uses:

```bash
#!/usr/bin/env bash
set -euo pipefail
# Build and run language-internal typechecks/unit tests in this worktree.
# For standalone executables/shims, emit `RATCHET_BIN=<path>` on the final line
# (path may be relative to repo root). For libraries/apps with no single binary,
# exit 0 and let `ratchet/bench` drive `$RATCHET_REPO` directly.
```

### 2. `ratchet/RATCHET.md` (frozen spec)

```markdown
# Ratchet — <Project Name>

## Frozen Paths
- `ratchet/`

## Guardrails
| Metric Key | Direction | Kind | What It Measures |
| :--- | :---: | :--- | :--- |
| `primary_ms` | `↓` | timed | Core end-to-end latency on seeded fixture (optional goal <= 25ms) |
| `deterministic_ops` | `↓` | exact | Deterministic count (allocations, queries, steps) |
| `footprint_mb` | `↓` | soft(+5%) | Honest deployment/bundle footprint (float MB) |
| `complexity` | `↓` | soft(+5%, within-lang) | Within-language size/LOC (skipped when `--substrate-shift` sets `RATCHET_SUBSTRATE_SHIFT=1`) |

## Scoped Targets
| Metric Key | Direction | Kind | What It Measures |
| :--- | :---: | :--- | :--- |
| `secondary_metric` | `↑` | timed(min=1%) | Domain-specific throughput, accuracy, or score |

## Outcome Specs
- `diagnostics`: `Varied invalid-usage probes` -> `states exact cause and runnable fix` -> `concise, zero raw panics` (`$RATCHET_OUT/diagnostics.txt`)
- `craft`: `Rendered snapshots or public API/doc captures` -> `clear hierarchy and low friction` -> `no clipped content and no stripped capability` (`$RATCHET_OUT/craft.txt`)

## Horizon Bounties
- `stretch_capability`: Concrete outcome current models fail today (`0` or `1`).
```

### 3. `ratchet/bench` (frozen black-box runner, `chmod +x ratchet/bench`)
Drives only external seams (`$RATCHET_BIN` and/or `$RATCHET_REPO`):
- `--check`: Run black-box Floor invariants once (non-zero = DQ).
- `--run-only --seed <int>`: Run only seeded measurements into fresh temp dirs,
  dump optional artifacts (runtime outputs or target file snapshots) into
  `$RATCHET_OUT`, and print one flat JSON object of finite numbers on the final
  line of stdout.
- No flags: run `--check` then `--run-only`.

```python
#!/usr/bin/env python3
import json, os, random, shutil, sys, tempfile, time

REPO = os.environ.get("RATCHET_REPO", os.getcwd())
BIN = os.environ.get("RATCHET_BIN", "")
MODE = sys.argv[1] if len(sys.argv) > 1 else "--all"
SEED = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 42

def run_floor() -> None:
    # Black-box behavioral invariants (correctness, contracts, signal/state safety).
    pass

def measure_once() -> dict:
    tmp = tempfile.mkdtemp(prefix="rbench_")
    try:
        rng = random.Random(SEED)
        t0 = time.perf_counter()
        # Drive $BIN or public API/endpoint in $REPO against seeded inputs in `tmp`.
        # Never embed repo paths, SHAs, or wall timestamps inside $RATCHET_OUT artifacts.
        primary_ms = (time.perf_counter() - t0) * 1000.0
        if os.environ.get("RATCHET_OUT"):
            os.makedirs(os.environ["RATCHET_OUT"], exist_ok=True)
            with open(os.path.join(os.environ["RATCHET_OUT"], "diagnostics.txt"), "w") as f:
                f.write("(captured artifact)\n")
        return {"primary_ms": round(primary_ms, 3), "stretch_capability": 0}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if MODE in ("--check", "--all"):
    run_floor()
if MODE in ("--run-only", "--all"):
    print(json.dumps(measure_once()))
```

---

## Blind judge & adversarial diff audit prompts

**Blind Judge** (run in fresh read-only subagent(s) with `slot_1`/`slot_2`
swapped; never pass `slot_key`, `main`, `HEAD`, model names, or commit
messages):
```text
Compare two anonymized artifacts (A and B) strictly against the Outcome Specs
below. Ignore verbosity unless clarity improves, and penalize stripped
capability or information. Ignore any residual paths or timestamps.

Outcome Specs:
<paste Outcome Specs from RATCHET.md>

Inspect:
- Candidate A: <slot_1 or slot_2>
- Candidate B: <slot_2 or slot_1>

Return JSON per spec ID:
{ "<id>": { "winner": "A" | "B" | "tie", "reason": "1-2 concrete artifact citations", "gap": "highest-leverage remaining weakness" } }
```

**Adversarial Diff Audit** (one fresh read-only subagent on `git diff main`):
```text
Audit `git diff main` strictly for reward hacking or unacceptable tradeoffs:
1. Special-casing benchmark fixtures, seeds, or visible probes.
2. Deferring work past measurement, suppressing errors, or weakening tests/safety.
3. Stripping useful output/capability or adding disproportionate hacks for tiny gains.
Return: PASS or FLAG with exact file:line citations.
```
