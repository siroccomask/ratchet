---
name: ratchet
description: >-
  Keep any codebase ratcheted across AI model releases and implementation
  languages using specialized, outcome-driven ratchets and continuous
  improvement. Use when the user invokes `ratchet` (or `/ratchet`), asks to
  define personalized soft metrics or outcome specs for a repo, check which
  model or language holds current marks, or test whether a newer model or
  substrate can beat `main`.
---

# Ratchet

## Why a ratchet beats a benchmark here

A benchmark summarizes a population with statistics. A ratchet pushes one
codebase along the specific axis you care about.

Public benchmarks fail you on real software for three reasons:

1. Population statistics hide specific gaps. A leaderboard gain says nothing
   about your code.
2. Frontier labs measure generic tasks, not the exact numbers and subjective
   outcomes you care about.
3. Public tests leak into training data and top out near 100%. A private check
   on your own repo stays unseen and turns each stronger model into merged wins
   you keep.

Separate what good looks like (frozen, implementation-undefined) from how you
build it (free to change—code, architecture, even language). `main` is the
ratchet pawl: merging a verified winner clicks the bar forward with zero
threshold bookkeeping.

## Three primitives, four small files

```text
./ratchet.build        # UNFROZEN build adapter: builds + runs internal tests (optional RATCHET_BIN=<path>)
ratchet/
├── RATCHET.md         # FROZEN spec: Guardrails, optional Targets/Bounties, and Outcome Specs
├── bench              # FROZEN external-boundary runner: --check (Floor once), --run-only (JSON + $RATCHET_OUT)
└── log.tsv            # Append-on-merge belt log (date, commit, model, substrate, strategy, metrics, note)
```

1. **Floor (`bench --check`):** Hard external-boundary invariants. Break one
   and the run fails regardless of score.
2. **Metrics (`RATCHET.md` + `bench --run-only`):** Numbers you push down (`↓`)
   or up (`↑`), with optional goal ceilings (e.g., `goal <= 25ms`) while `main`
   stays the live pawl. Three kinds: `timed` (paired-delta noise gate), `exact`
   (zero pair regressions), and `soft(+N%)` (tradeoff tolerance band). Pick
   3–7 core Guardrails that must not regress. Add unlimited Scoped Targets and
   `0 -> 1` Horizon Bounties (things today's models fail) without blocking
   unrelated wins.
3. **Outcome specs (`$RATCHET_OUT`):** Outcome-known, implementation-undefined
   specs graded blind head-to-head against `main` from captured artifacts
   (runtime outputs or code/API snapshots). Use fresh read-only blind judge(s)
   in swapped order (`slot_1`/`slot_2`)—scaling to multiple lenses or model
   families when the axis is broad—so a win must be unambiguous (ties keep
   `main`). Never use `1-5` Likert scales; they drift across judge models and
   top out.

Because `./ratchet.build` is unfrozen while `ratchet/` is frozen, language and
runtime choice become tunable variables. `main` and a Challenger branch can run
different languages under the same ruler.

## Writing timeless targets (The Four Tests)

Ratchet targets sit above unit tests and below vague vibes. Check every target
against four tests before adding it to `RATCHET.md`:

1. **Rewrite test:** Deleting `src/` and rebuilding in another architecture or
   language leaves the spec valid unchanged. Speak only at external seams
   (inputs, outputs, protocols, rendered views, resource use). Tag single-language
   size metrics `within-lang`.
2. **Artifact test:** A blind judge can decide from a captured artifact alone,
   with no author notes. Cut empty adjectives (*fast, clean, helpful*) and
   describe observable behavior.
3. **Gradient test:** Put binary correctness checks in the Floor. Ratchet
   targets must either leave room to improve or sit above today's model ceiling
   as a Horizon Bounty.
4. **Counter-weight test:** Vary seeds and inputs to block hardcoding. Pair
   every Outcome spec with an anti-pattern constraint that penalizes both
   verbosity and stripped capability.

Write every Outcome spec with one pattern:
`[Boundary probe class] -> [Observable outcome] -> [Anti-pattern constraint] (Artifact: $RATCHET_OUT/<file>)`.

## Modes

- `ratchet init` — Create `./ratchet.build`, `ratchet/RATCHET.md`, frozen
  `ratchet/bench`, and the first row of `ratchet/log.tsv`.
- `ratchet beat [tune | clean-room [<seam>] [--lang <lang>] | prune | <target>]`
  — Challenge `main` on a fresh branch against the frozen ruler.
- `ratchet status [dir]` — Read `ratchet/log.tsv` in one repo or across a
  projects folder to see which `(model, substrate)` holds each belt and how
  stale it is.

Run [scripts/verify.py](./scripts/verify.py) for mechanical enforcement (ruler
locks, twin-worktree interleaved A/B, opaque artifact slots, `status`, and
`log.tsv`). If only `SKILL.md` is installed, run the equivalent `git` and
interleaved steps directly. Load [references/templates.md](./references/templates.md)
during `ratchet init` (and for judge/audit prompts during `ratchet beat`).

## 1. Initialize (`ratchet init`)

1. Inspect the codebase, its external boundary, its tests, and the exact
   outcomes the user cares about for this project.
2. Propose `./ratchet.build`, 3–7 Guardrails, 1–3 Outcome specs, and optional
   Scoped Targets or Horizon Bounties. Check every item against the Four Tests.
3. Apply user edits, write the files, and verify `./ratchet.build`,
   `bench --check`, and two `--run-only` runs produce clean, repeatable JSON.
   Stamp the initial `(model, substrate)` baseline with `verify.py log`.

**Done when:** All contract files and `ratchet/log.tsv` exist, every target
passes the Four Tests, `--check` passes, and two runs emit consistent JSON.

## 2. Challenge `main` (`ratchet beat`)

1. Branch cleanly (`ratchet/<model>-<YYYYMMDD>`) and leave `ratchet/` and all
   declared frozen paths untouched.
2. Pick a tactic (default `tune`):
   - `tune` (Exploit): Profile and improve existing code in place.
   - `clean-room [<seam>] [--lang <lang>]` (Explore): Replace one bounded
     module—or all of `src/` plus `./ratchet.build` to test another language—
     while withholding prior code and old attempt notes so the challenger
     escapes old local optima.
   - `prune` (Deletion): Hold Guardrails steady while cutting size, footprint,
     or dependencies (`--prune`).
   - `<target>`: Push one Scoped Target, Outcome spec, or Horizon Bounty while
     holding Guardrails steady.
3. Iterate and commit Challenger changes cleanly before verifying.
4. Verify without self-grading:
   - Run `python3 <skill_dir>/scripts/verify.py compare --base main` (add
     `--substrate-shift` on language swaps, `--prune` on deletions, or
     `--pairs`/`--min-pct` for suite speed and sensitivity).
   - For Outcome specs, pass only `slot_1` and `slot_2` from `verify.py` to
     fresh read-only blind judge(s) in both orders (prefer a different model
     family, or multiple lenses for broad craft). Require an unambiguous
     swapped win to dethrone `main`. Use cited gaps to guide another pass if
     Challenger falls short, then re-verify fresh.
   - Run one fresh read-only audit of `git diff main` hunting fixture
     special-casing, deferred work, stripped capability, or ugly hacks.
5. Present the Champion-vs-Challenger table, blind judge verdict, unlocked
   Horizon Bounties, and diffstat. Accept only Pareto wins (Floor green, at
   least one win, zero Guardrail or Outcome regressions, clean diff audit). Append to
   `ratchet/log.tsv` with `verify.py log` only when accepted or merged.

**Done when:** Verification, blind judging, and diff audit finish, and the
branch is either ready to merge with its `log.tsv` stamp or rejected with
findings.

## 3. Check belt holders (`ratchet status [dir]`)

Run `python3 <skill_dir>/scripts/verify.py status [dir]` to see each repo's
reigning `(model, substrate)`, age, strategy, and latest metrics.
