# Ratchet

Tomorrow a better AI model will ship, and your codebase will still look like
yesterday's model wrote it.

Most developers judge new models with public benchmarks. That gets the question
backward.

## Why benchmarks miss the point

Standardized tests give you statistics about a population. They tell you almost
nothing about one individual.

Public AI benchmarks are standardized tests for models, and they fail you for
three reasons:

1. Population statistics hide specific gaps. A model can jump four points on a
   leaderboard and still write worse code along the axes you care about.
2. Frontier labs measure generic tasks, not the startup speed, memory budget,
   or error clarity you care about.
3. Benchmarks end up in training data, top out near 100%, and get gamed for
   launch charts. A private check on your own repo stays unseen.

*(For the formal statistical framing behind these three points, see [below](#formally-the-statistical-case).)*

## What a ratchet does instead

A benchmark measures a population. A ratchet pushes one codebase along the
specific axis you care about.

You write down what good looks like for your software once: hard checks that
must pass, numbers you want to push, and real outputs a blind judge can compare.
You freeze that ruler. Everything behind it—the code, the architecture, even the
language—stays free to change.

That last part matters more than it used to. Before coding agents, you wrote a
tool in whichever language you already knew. With a frozen external ruler, you
can test whether another language fits the job better and keep whichever wins on
your own numbers.

When a stronger model ships, you point it at `main` on a fresh branch. If the
branch passes every check and beats `main` cleanly, you merge it. Now `main` is
the new bar. Months later, you can check `ratchet/log.tsv`, see that a repo has
not been touched since GPT 6.2, and run it again. Your software scales with
model intelligence instead of freezing in place.

## How it works

A ratcheted repo keeps four small files:

```text
./ratchet.build        # unfrozen: builds and runs internal tests in any language
ratchet/
├── RATCHET.md         # frozen: what you measure and what outcomes matter
├── bench              # frozen: runs hard checks (--check) and emits JSON (--run-only)
└── log.tsv            # one line per merged win: date, commit, model, substrate, strategy, metrics, note
```

- Floor (`bench --check`): Hard correctness checks. Break one and the run fails,
  no matter how fast it runs.
- Metrics (`RATCHET.md` + `bench --run-only`): Numbers you want to push down or
  up. The verifier builds `main` and your branch in clean twin worktrees and
  runs them in alternating pairs so laptop noise cannot fake a win.
- Outcome specs (`$RATCHET_OUT`): Qualities you cannot reduce to a number, such
  as error clarity, layout craft, or API ergonomics. Instead of 1-to-5 scores
  that drift across model generations, blind read-only judging compares captured
  outputs or code snapshots side by side in swapped order so `main` only loses
  to a clear win.
- Three ways to challenge `main`: `tune` (improve existing code), `clean-room`
  (delete a module or swap languages without showing the old code), and `prune`
  (hold metrics steady while cutting size and complexity).

## Using the skill

Drop this folder into any agent skill directory (Antigravity, Codex, Claude
Code, Pi, OpenCode, or Cursor):

```text
ratchet/
├── README.md              # human guide (not loaded into agent context)
├── SKILL.md               # agent instructions
├── references/
│   └── templates.md       # starter templates for `ratchet init`
└── scripts/
    └── verify.py          # zero-dependency Python verifier
```

Three commands drive everything:

- `ratchet init` — Set up `./ratchet.build`, `ratchet/RATCHET.md`,
  `ratchet/bench`, and your first log line.
- `ratchet beat [tune | clean-room [<seam>] [--lang <lang>] | prune | <target>]`
  — Challenge `main` when a new model drops or when you want to test another
  language.
- `ratchet status [dir]` — Check which model and language hold the belt across
  one repo or a whole folder of projects.

## Formally: the statistical case

The three problems above are not casual complaints. They are standard failures
of statistical modeling when you apply population benchmarks to a single
codebase:

1. Group-to-individual inference error (the ecological fallacy): Population
   statistics—means, percentiles, and aggregate pass rates—only predict an
   individual case when that case is exchangeable with the sample. A real
   codebase has a unique, high-dimensional profile of language, constraints,
   and architecture; inferring a win on your repo from a population score is a
   modeling error.
2. Surrogate objective mismatch: Every benchmark encodes a fixed loss function
   (its task mix, weights, and scoring rule). Selecting or tuning models
   against that surrogate misaligns with the real multi-objective surface of
   your repository.
3. Contamination, saturation, and Goodhart's Law: Public benchmarks lose
   held-out independence once tasks leak into training corpora or labs optimize
   toward the leaderboard proxy. As scores crowd the ceiling, the benchmark
   loses discriminative power.

A ratchet resolves all three by evaluating directly on the target distribution—
your own unseen codebase—under a frozen external contract.
