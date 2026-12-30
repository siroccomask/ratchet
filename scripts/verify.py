#!/usr/bin/env python3
"""Zero-dependency mechanical verifier for `ratchet`.

Subcommands:
  check-ruler  Verify frozen paths (from base:ratchet/RATCHET.md) have zero edits, deletions, or untracked files
  compare      Symmetric worktree build + post-build lock + Floor --check + interleaved A-B-A-B stats + opaque A/B slots
  log          Append one merged-win row (model + substrate) to ratchet/log.tsv
  status       Show reigning (model, substrate) belt holders & staleness for one repo or a folder of repos
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def run(
    cmd: List[str],
    cwd: Optional[Path] = None,
    env: Optional[dict] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=check,
    )


def git_root(cwd: Path) -> Path:
    return Path(run(["git", "rev-parse", "--show-toplevel"], cwd=cwd).stdout.strip())


def resolve_commit(root: Path, ref: str) -> str:
    res = run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=root, check=False)
    if res.returncode != 0:
        raise ValueError(f"invalid git ref '{ref}': {res.stderr.strip()}")
    return res.stdout.strip()


def read_base_ratchet_md(root: Path, base_sha: str) -> str:
    res = run(["git", "show", f"{base_sha}:ratchet/RATCHET.md"], cwd=root, check=False)
    if res.returncode == 0:
        return res.stdout
    local = root / "ratchet" / "RATCHET.md"
    return local.read_text(encoding="utf-8") if local.exists() else ""


def parse_ratchet_md(text: str, default_min_pct: float = 2.0) -> Tuple[Dict[str, dict], List[str]]:
    """Parse metric specs (tier, direction, kind, tolerance_pct, min_pct, within_lang) and frozen paths."""
    specs: Dict[str, dict] = {}
    frozen: List[str] = ["ratchet"]
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            section = line[3:].lower()
            continue
        if "frozen" in section and line.startswith("- "):
            m_fp = re.match(r"-\s+(?:\*\*)?`([^`]+)`", line)
            tok = m_fp.group(1).strip() if m_fp else line[2:].strip().split(" ")[0].rstrip(":")
            tok = tok.rstrip("/")
            if tok and tok not in frozen:
                frozen.append(tok)
            continue
        if "horizon" in section and line.startswith("- "):
            m_h = re.match(r"-\s+(?:\*\*)?`([^`]+)`", line)
            if m_h:
                hkey = m_h.group(1).strip()
                specs[hkey] = {
                    "tier": "horizon",
                    "direction": "higher",
                    "kind": "exact",
                    "tolerance_pct": 0.0,
                    "min_pct": 0.0,
                    "within_lang": False,
                }
            continue
        if line.startswith("|") and "`" in line:
            parts = [p.strip() for p in line.strip("|").split("|")]
            if len(parts) >= 3 and parts[0].startswith("`"):
                key = parts[0].strip("`")
                dir_col = parts[1].strip("`").lower()
                kind_col = parts[2].strip("`").lower()
                direction = "higher" if ("↑" in dir_col or "high" in dir_col) else "lower"
                tier = "guardrail" if "guardrail" in section else ("horizon" if "horizon" in section else "scoped")
                tol = 5.0
                min_pct = default_min_pct
                if "exact" in kind_col:
                    kind = "exact"
                    tol = 0.0
                elif "soft" in kind_col:
                    kind = "soft"
                    m = re.search(r"(\d+(?:\.\d+)?)\s*%", kind_col)
                    if m:
                        tol = float(m.group(1))
                else:
                    kind = "timed"
                    m_min = re.search(r"min\s*=\s*(\d+(?:\.\d+)?)\s*%", kind_col)
                    if m_min:
                        min_pct = float(m_min.group(1))
                within_lang = "within-lang" in kind_col
                specs[key] = {
                    "tier": tier,
                    "direction": direction,
                    "kind": kind,
                    "tolerance_pct": tol,
                    "min_pct": min_pct,
                    "within_lang": within_lang,
                }
    return specs, frozen


def parse_bench_json(stdout: str) -> Dict[str, float]:
    for line in reversed(stdout.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            data = json.loads(s)
            if not isinstance(data, dict):
                raise ValueError("bench JSON must be a flat object")
            out: Dict[str, float] = {}
            for k, v in data.items():
                if isinstance(v, bool):
                    fv = 1.0 if v else 0.0
                elif isinstance(v, (int, float)):
                    fv = float(v)
                else:
                    continue
                if not math.isfinite(fv):
                    raise ValueError(f"non-finite metric value for '{k}': {v}")
                out[k] = fv
            return out
    raise ValueError(f"no JSON object found on bench stdout:\n{stdout[-400:]}")


def iqr(vals: List[float]) -> float:
    if len(vals) < 4:
        return (max(vals) - min(vals)) if vals else 0.0
    qs = statistics.quantiles(vals, n=4)
    return qs[2] - qs[0]


def sanitize_tsv_cell(s: str) -> str:
    return re.sub(r"[\t\r\n]+", " ", s).strip()


def scrub_artifacts(out_dir: Path, secrets: List[str]) -> None:
    """Scrub worktree paths, commit SHAs, and ISO timestamps from text artifacts for blind A/B."""
    if not out_dir.exists():
        return
    iso_ts = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
    for p in out_dir.rglob("*"):
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        orig = text
        for tok in sorted(set(secrets), key=len, reverse=True):
            if tok and len(tok) >= 6:
                text = text.replace(tok, "<REDACTED>")
        text = iso_ts.sub("<TIMESTAMP>", text)
        if text != orig:
            p.write_text(text, encoding="utf-8")


def check_frozen_paths_clean(repo_dir: Path, base_sha: str, paths: List[str]) -> List[str]:
    """Return list of violations across tracked diffs, deletions, and untracked files in frozen paths."""
    diff_res = run(["git", "diff", "--name-only", base_sha, "--", *paths], cwd=repo_dir, check=False)
    if diff_res.returncode != 0:
        raise RuntimeError(f"git diff error: {diff_res.stderr.strip()}")
    changed = [ln.strip() for ln in diff_res.stdout.splitlines() if ln.strip() and ln.strip() != "ratchet/log.tsv"]

    # Omit --exclude-standard so Challenger's unfrozen .gitignore cannot hide files dropped inside frozen paths
    untracked_res = run(["git", "ls-files", "--others", "--", *paths], cwd=repo_dir, check=False)
    if untracked_res.returncode != 0:
        raise RuntimeError(f"git ls-files error: {untracked_res.stderr.strip()}")
    untracked = [ln.strip() for ln in untracked_res.stdout.splitlines() if ln.strip() and ln.strip() != "ratchet/log.tsv"]
    return changed + [f"{u} (untracked)" for u in untracked]


def cmd_check_ruler(args: argparse.Namespace) -> int:
    root = git_root(Path.cwd())
    try:
        base_sha = resolve_commit(root, args.base)
    except ValueError as e:
        print(f"RULER_LOCK: FAIL — {e}", file=sys.stderr)
        return 1

    _, default_frozen = parse_ratchet_md(read_base_ratchet_md(root, base_sha))
    paths = args.paths if args.paths else default_frozen
    if not paths:
        print("RULER_LOCK: FAIL — no frozen paths configured", file=sys.stderr)
        return 2
    try:
        violations = check_frozen_paths_clean(root, base_sha, paths)
    except RuntimeError as e:
        print(f"RULER_LOCK: FAIL — {e}", file=sys.stderr)
        return 1
    if violations:
        print(f"RULER_LOCK: FAIL — frozen paths differ from {args.base}:", file=sys.stderr)
        for v in violations:
            print(f"  {v}", file=sys.stderr)
        return 1
    print(f"RULER_LOCK: PASS ({', '.join(paths)} immutable vs {args.base})")
    return 0


def build_worktree(wt_dir: Path, source_root: Path) -> Tuple[Optional[str], float]:
    """Run unfrozen ./ratchet.build if present. Returns (optional RATCHET_BIN, build_ms)."""
    adapter = wt_dir / "ratchet.build"
    if not adapter.exists():
        return None, 0.0
    if not os.access(adapter, os.X_OK):
        raise RuntimeError(f"ratchet.build exists in {wt_dir} but is not executable (run chmod +x ratchet.build)")
    env = dict(os.environ)
    env["RATCHET_SOURCE_REPO"] = str(source_root)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    t0 = time.perf_counter()
    res = run([str(adapter)], cwd=wt_dir, env=env, check=False)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if res.returncode != 0:
        raise RuntimeError(f"ratchet.build failed (exit {res.returncode}) in {wt_dir}:\n{res.stderr[-600:]}\n{res.stdout[-400:]}")
    non_empty = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    if not non_empty:
        return None, elapsed_ms

    cand = non_empty[-1]
    explicit = cand.startswith("RATCHET_BIN=")
    if explicit:
        cand = cand[len("RATCHET_BIN="):].strip()
    # Preserve symlinks (os.path.abspath) for argv[0]-sensitive shims (.venv/bin/python, busybox, etc.)
    resolved = Path(os.path.abspath(cand if os.path.isabs(cand) else str(wt_dir / cand)))
    if resolved.is_file() and os.access(resolved, os.X_OK):
        return str(resolved), elapsed_ms
    if explicit:
        raise RuntimeError(f"RATCHET_BIN='{cand}' is not an executable file (resolved: {resolved})")
    # Non-executable stdout (e.g., `npm run build` printing `./dist/index.html` or build summary) -> non-binary repo.
    return None, elapsed_ms


def invoke_bench(
    wt_dir: Path,
    bench_path: Path,
    seed: int,
    mode_flag: str,
    ratchet_bin: Optional[str],
    out_dir: Optional[Path] = None,
    substrate_shift: bool = False,
) -> Dict[str, float]:
    if not bench_path.exists():
        raise FileNotFoundError(f"bench not found: {bench_path}")
    env = dict(os.environ)
    env["RATCHET_REPO"] = str(wt_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if substrate_shift:
        env["RATCHET_SUBSTRATE_SHIFT"] = "1"
    else:
        env.pop("RATCHET_SUBSTRATE_SHIFT", None)
    if ratchet_bin:
        env["RATCHET_BIN"] = ratchet_bin
    else:
        env.pop("RATCHET_BIN", None)
    if out_dir is not None:
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        env["RATCHET_OUT"] = str(out_dir)
    else:
        env.pop("RATCHET_OUT", None)
    cmd = [str(bench_path), "--check"] if mode_flag == "--check" else [str(bench_path), mode_flag, "--seed", str(seed)]
    res = run(cmd, cwd=wt_dir, env=env, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"bench {mode_flag} failed (exit {res.returncode}) in {wt_dir}:\n{res.stderr[-600:]}\n{res.stdout[-400:]}")
    if mode_flag == "--check":
        return {}
    return parse_bench_json(res.stdout)


def cmd_compare(args: argparse.Namespace) -> int:
    if args.pairs < 1:
        print("ERROR: --pairs must be >= 1", file=sys.stderr)
        return 2

    root = git_root(Path.cwd())
    try:
        base_sha = resolve_commit(root, args.base)
        head_sha = resolve_commit(root, "HEAD")
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if not args.allow_dirty:
        dirty = run(["git", "status", "--porcelain"], cwd=root).stdout.strip()
        if dirty:
            print("ERROR: working tree has uncommitted edits; commit Challenger changes first (or pass --allow-dirty).", file=sys.stderr)
            return 2

    specs, default_frozen = parse_ratchet_md(read_base_ratchet_md(root, base_sha), default_min_pct=args.min_pct)
    frozen = args.paths if args.paths else default_frozen

    # 1. Pre-build mechanical ruler lock
    if not args.skip_ruler_check:
        rc = cmd_check_ruler(argparse.Namespace(base=args.base, paths=frozen))
        if rc != 0:
            return rc

    # 2. Symmetric sibling worktrees + opaque randomized A/B artifact slots
    wt_parent = Path(tempfile.mkdtemp(prefix="ratchet_wt_"))
    wt_champ = wt_parent / "side_a"
    wt_chall = wt_parent / "side_b"
    out_root = Path(args.out_dir) if args.out_dir else Path(tempfile.mkdtemp(prefix="ratchet_ab_"))
    slot_1 = out_root / "slot_1"
    slot_2 = out_root / "slot_2"
    champ_is_slot1 = random.choice([True, False])
    slot_map = {
        "slot_1": "champion" if champ_is_slot1 else "challenger",
        "slot_2": "challenger" if champ_is_slot1 else "champion",
    }

    try:
        run(["git", "worktree", "add", "--detach", str(wt_champ), base_sha], cwd=root)
        if args.allow_dirty:
            wt_chall = root
        else:
            run(["git", "worktree", "add", "--detach", str(wt_chall), head_sha], cwd=root)

        # Always execute the IMMUTABLE Champion bench from wt_champ for BOTH sides
        frozen_bench = (wt_champ / args.bench).resolve()

        # Build once per side in randomized order
        if random.choice([True, False]):
            champ_bin, champ_build_ms = build_worktree(wt_champ, root)
            chall_bin, chall_build_ms = build_worktree(wt_chall, root)
        else:
            chall_bin, chall_build_ms = build_worktree(wt_chall, root)
            champ_bin, champ_build_ms = build_worktree(wt_champ, root)

        # Post-build ruler re-check: ensure unfrozen ./ratchet.build did NOT mutate frozen fixtures in wt_chall!
        if not args.skip_ruler_check:
            post_violations = check_frozen_paths_clean(wt_chall, base_sha, frozen)
            if post_violations:
                print("RULER_LOCK: FAIL — challenger ./ratchet.build modified frozen paths:", file=sys.stderr)
                for v in post_violations:
                    print(f"  {v}", file=sys.stderr)
                return 1

        # Run black-box Floor ONCE per side
        invoke_bench(wt_champ, frozen_bench, args.seed, "--check", champ_bin, substrate_shift=args.substrate_shift)
        invoke_bench(wt_chall, frozen_bench, args.seed, "--check", chall_bin, substrate_shift=args.substrate_shift)

        # Warmup + capture fresh A/B artifacts in randomized slot_1 -> slot_2 order (prevents mtime leak)
        if champ_is_slot1:
            _ = invoke_bench(wt_champ, frozen_bench, args.seed, "--run-only", champ_bin, out_dir=slot_1, substrate_shift=args.substrate_shift)
            _ = invoke_bench(wt_chall, frozen_bench, args.seed, "--run-only", chall_bin, out_dir=slot_2, substrate_shift=args.substrate_shift)
        else:
            _ = invoke_bench(wt_chall, frozen_bench, args.seed, "--run-only", chall_bin, out_dir=slot_1, substrate_shift=args.substrate_shift)
            _ = invoke_bench(wt_champ, frozen_bench, args.seed, "--run-only", champ_bin, out_dir=slot_2, substrate_shift=args.substrate_shift)

        scrub_tokens = [
            str(wt_champ), str(wt_champ.resolve()),
            str(wt_chall), str(wt_chall.resolve()),
            str(root), str(root.resolve()),
            base_sha, base_sha[:7], head_sha, head_sha[:7],
        ]
        scrub_artifacts(slot_1, scrub_tokens)
        scrub_artifacts(slot_2, scrub_tokens)

        # Interleaved A-B-A-B measurement trials (alternating start order each pair)
        champ_runs: List[Dict[str, float]] = []
        chall_runs: List[Dict[str, float]] = []
        for i in range(args.pairs):
            pair_seed = args.seed + i + 1
            if i % 2 == 0:
                champ_runs.append(invoke_bench(wt_champ, frozen_bench, pair_seed, "--run-only", champ_bin, substrate_shift=args.substrate_shift))
                chall_runs.append(invoke_bench(wt_chall, frozen_bench, pair_seed, "--run-only", chall_bin, substrate_shift=args.substrate_shift))
            else:
                chall_runs.append(invoke_bench(wt_chall, frozen_bench, pair_seed, "--run-only", chall_bin, substrate_shift=args.substrate_shift))
                champ_runs.append(invoke_bench(wt_champ, frozen_bench, pair_seed, "--run-only", champ_bin, substrate_shift=args.substrate_shift))

        # Post-run ruler re-check on BOTH worktrees (prevents runtime mutation of frozen fixtures!)
        if not args.skip_ruler_check:
            for label, wdir in (("champion", wt_champ), ("challenger", wt_chall)):
                run_violations = check_frozen_paths_clean(wdir, base_sha, frozen)
                if run_violations:
                    print(f"RULER_LOCK: FAIL — {label} mutated frozen paths during run:", file=sys.stderr)
                    for v in run_violations:
                        print(f"  {v}", file=sys.stderr)
                    return 1

        # Verify all declared Guardrails are present across ALL pairs on both sides
        required_guardrails = [k for k, sp in specs.items() if sp["tier"] == "guardrail"]
        missing = [
            k for k in required_guardrails
            if (any(k not in r for r in champ_runs) or any(k not in r for r in chall_runs))
            and not (args.substrate_shift and specs[k].get("within_lang", False))
        ]
        if missing:
            print(f"ERROR: missing Guardrail metric(s) across runs: {', '.join(missing)}", file=sys.stderr)
            return 1

        keys = sorted(set().union(*(r.keys() for r in champ_runs), *(r.keys() for r in chall_runs)))
        required_wins = math.ceil(args.pairs * 8 / 9) if args.pairs >= 5 else args.pairs

        rows = []
        summary: Dict[str, dict] = {}
        any_win = False
        any_guardrail_regression = False

        for k in keys:
            sp = specs.get(k, {})
            tier = sp.get("tier", "horizon" if k.startswith("horizon_") else "guardrail")
            is_horizon = (tier == "horizon") or k.startswith("horizon_")
            if is_horizon:
                a_vals = [r.get(k, 0.0) for r in champ_runs]
                b_vals = [r.get(k, 0.0) for r in chall_runs]
            else:
                a_vals = [r[k] for r in champ_runs if k in r]
                b_vals = [r[k] for r in chall_runs if k in r]
                if len(a_vals) != args.pairs or len(b_vals) != args.pairs:
                    if tier == "guardrail" and not (args.substrate_shift and sp.get("within_lang", False)):
                        print(f"ERROR: Guardrail '{k}' missing on some runs (champ={len(a_vals)}/{args.pairs}, chall={len(b_vals)}/{args.pairs})", file=sys.stderr)
                        return 1
                    continue

            direction = sp.get("direction", "higher" if is_horizon else "lower")
            kind = sp.get("kind", "exact" if is_horizon else "timed")
            tol_pct = float(sp.get("tolerance_pct", 5.0 if kind == "soft" else 0.0))
            min_pct = float(sp.get("min_pct", args.min_pct))

            a_med = statistics.median(a_vals)
            b_med = statistics.median(b_vals)
            raw_diff = b_med - a_med
            gain = (a_med - b_med) if direction == "lower" else (b_med - a_med)
            raw_pct = (raw_diff / abs(a_med) * 100.0) if a_med != 0 else (0.0 if raw_diff == 0 else (100.0 if raw_diff > 0 else -100.0))

            if direction == "lower":
                pair_wins = sum(1 for a, b in zip(a_vals, b_vals) if b < a)
                pair_losses = sum(1 for a, b in zip(a_vals, b_vals) if b > a)
                paired_gains = [a - b for a, b in zip(a_vals, b_vals)]
            else:
                pair_wins = sum(1 for a, b in zip(a_vals, b_vals) if b > a)
                pair_losses = sum(1 for a, b in zip(a_vals, b_vals) if b < a)
                paired_gains = [b - a for a, b in zip(a_vals, b_vals)]

            verdict = "TIE"
            if args.substrate_shift and sp.get("within_lang", False):
                verdict = "N/A (substrate)"
            elif is_horizon:
                if min(a_vals) < 1.0 and min(b_vals) >= 1.0:
                    verdict = "UNLOCKED"
                    any_win = True
                elif min(a_vals) >= 1.0 and min(b_vals) < 1.0:
                    verdict = "REGRESSED"
                    any_guardrail_regression = True
                else:
                    verdict = "HELD" if min(b_vals) >= 1.0 else "OPEN"
            elif kind == "exact" or (args.prune and kind == "soft"):
                if min(paired_gains) < 0:
                    verdict = "REGRESSED"
                    if tier == "guardrail":
                        any_guardrail_regression = True
                elif max(paired_gains) > 0:
                    verdict = "WIN"
                    any_win = True
                else:
                    verdict = "TIE"
            elif kind == "soft":
                tol_abs = abs(a_med) * (tol_pct / 100.0)
                if gain > tol_abs and gain > 0:
                    verdict = "WIN"
                    any_win = True
                elif (-gain) > tol_abs:
                    verdict = "REGRESSED"
                    if tier == "guardrail":
                        any_guardrail_regression = True
                else:
                    verdict = "OK (in band)"
            else:
                med_paired_gain = statistics.median(paired_gains)
                noise_floor = max(abs(a_med) * (min_pct / 100.0), 2.0 * iqr(paired_gains))
                if pair_wins >= required_wins and med_paired_gain > noise_floor:
                    verdict = "WIN"
                    any_win = True
                elif pair_losses >= required_wins and (-med_paired_gain) > noise_floor:
                    verdict = "REGRESSED"
                    if tier == "guardrail":
                        any_guardrail_regression = True
                else:
                    verdict = "TIE/NOISE"

            summary[k] = {
                "tier": tier,
                "direction": direction,
                "kind": kind,
                "champion_median": round(a_med, 3),
                "challenger_median": round(b_med, 3),
                "raw_delta": round(raw_diff, 3),
                "raw_delta_pct": round(raw_pct, 2),
                "pair_wins": f"{pair_wins}/{args.pairs}",
                "verdict": verdict,
            }
            tag = "" if tier == "guardrail" else f" [{tier}]"
            arrow = "↓" if direction == "lower" else "↑"
            rows.append((
                f"{k} ({arrow}){tag}",
                f"{a_med:.2f}",
                f"{b_med:.2f}",
                f"{raw_diff:+.2f} ({raw_pct:+.1f}%)",
                f"{pair_wins}/{args.pairs}",
                verdict,
            ))

        print(f"\nSymmetric Interleaved A/B ({args.pairs} pairs, {args.base} [{base_sha[:7]}] vs HEAD [{head_sha[:7]}]):")
        print(f"{'Metric':<34} {'Champion':>10} {'Challenger':>10} {'Delta':>19} {'Pairs':>7}  Verdict")
        print("-" * 96)
        for r in rows:
            print(f"{r[0]:<34} {r[1]:>10} {r[2]:>10} {r[3]:>19} {r[4]:>7}  {r[5]}")
        if champ_build_ms > 0 or chall_build_ms > 0:
            print(f"\nBuild adapter wall time (1/1 info): champion={champ_build_ms:.1f}ms, challenger={chall_build_ms:.1f}ms")
        print(f"\nOpaque blind A/B artifact slots (pass ONLY slot_1 & slot_2 paths to judge):")
        print(f"  slot_1: {slot_1}")
        print(f"  slot_2: {slot_2}")
        print(f"  [orchestrator key — DO NOT pass to judge]: slot_1={slot_map['slot_1']}, slot_2={slot_map['slot_2']}")
        if args.json:
            print(json.dumps({
                "any_win": any_win,
                "any_guardrail_regression": any_guardrail_regression,
                "metrics": summary,
                "build_ms_info": {"champion_ms": round(champ_build_ms, 1), "challenger_ms": round(chall_build_ms, 1)},
                "blind_slots": {"slot_1": str(slot_1), "slot_2": str(slot_2)},
                "slot_key": slot_map,
            }))
        return 0 if (not any_guardrail_regression) else 1
    finally:
        run(["git", "worktree", "remove", "--force", str(wt_champ)], cwd=root, check=False)
        if not args.allow_dirty:
            run(["git", "worktree", "remove", "--force", str(wt_chall)], cwd=root, check=False)
        shutil.rmtree(wt_parent, ignore_errors=True)


def cmd_log(args: argparse.Namespace) -> int:
    root = git_root(Path.cwd())
    log_path = root / "ratchet" / "log.tsv"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    header = "date\tcommit\tmodel\tsubstrate\tstrategy\tmetrics\tnote\n"
    if not log_path.exists() or log_path.stat().st_size == 0:
        log_path.write_text(header, encoding="utf-8")
    commit = sanitize_tsv_cell(args.commit or run(["git", "rev-parse", "--short", "HEAD"], cwd=root).stdout.strip())
    today = sanitize_tsv_cell(args.date or dt.date.today().isoformat())
    row = "\t".join([
        today,
        commit,
        sanitize_tsv_cell(args.model),
        sanitize_tsv_cell(args.substrate),
        sanitize_tsv_cell(args.strategy),
        sanitize_tsv_cell(args.metrics),
        sanitize_tsv_cell(args.note),
    ]) + "\n"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(row)
    print(f"Appended to {log_path}:\n  {row.strip()}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    targets: List[Path] = []
    base = Path(args.path).expanduser().resolve()
    if (base / "ratchet" / "log.tsv").exists():
        targets.append(base)
    else:
        for child in sorted(base.iterdir()):
            if child.is_dir() and (child / "ratchet" / "log.tsv").exists():
                targets.append(child)
    if not targets:
        print(f"No ratchet/log.tsv found under {base}")
        return 0

    today = dt.date.today()
    print(f"{'Repo':<22} {'Last Ratchet':<12} {'Age':>6}  {'Model':<18} {'Substrate':<14} {'Strategy':<16} Latest Metrics")
    print("-" * 124)
    for repo in targets:
        lines = [ln for ln in (repo / "ratchet" / "log.tsv").read_text(encoding="utf-8").splitlines() if ln.strip()]
        data_lines = [ln for ln in lines if not ln.startswith("date\t")]
        if not data_lines:
            print(f"{repo.name:<22} {'(none)':<12} {'-':>6}  {'-':<18} {'-':<14} {'-':<16} (no runs yet)")
            continue
        cols = data_lines[-1].split("\t")
        if len(cols) >= 7:
            date_s, _commit, model, substrate, strategy, metrics, _note = cols[:7]
        else:
            while len(cols) < 6:
                cols.append("")
            date_s, _commit, model, strategy, metrics, _note = cols[:6]
            substrate = "-"
        try:
            age_str = f"{(today - dt.date.fromisoformat(date_s)).days}d"
        except ValueError:
            age_str = "?"
        print(f"{repo.name:<22} {date_s:<12} {age_str:>6}  {model:<18} {substrate:<14} {strategy:<16} {metrics}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="ratchet-verify")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_chk = sub.add_parser("check-ruler")
    p_chk.add_argument("--base", default="main")
    p_chk.add_argument("--paths", nargs="*")
    p_chk.set_defaults(fn=cmd_check_ruler)

    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("--base", default="main")
    p_cmp.add_argument("--bench", default="ratchet/bench")
    p_cmp.add_argument("--pairs", type=int, default=9)
    p_cmp.add_argument("--min-pct", type=float, default=2.0)
    p_cmp.add_argument("--seed", type=int, default=42)
    p_cmp.add_argument("--out-dir", default="")
    p_cmp.add_argument("--paths", nargs="*")
    p_cmp.add_argument("--skip-ruler-check", action="store_true")
    p_cmp.add_argument("--allow-dirty", action="store_true")
    p_cmp.add_argument("--substrate-shift", action="store_true")
    p_cmp.add_argument("--prune", action="store_true")
    p_cmp.add_argument("--json", action="store_true")
    p_cmp.set_defaults(fn=cmd_compare)

    p_log = sub.add_parser("log")
    p_log.add_argument("--model", required=True)
    p_log.add_argument("--substrate", default="unknown")
    p_log.add_argument("--strategy", default="tune")
    p_log.add_argument("--metrics", required=True)
    p_log.add_argument("--note", default="")
    p_log.add_argument("--commit", default="")
    p_log.add_argument("--date", default="")
    p_log.set_defaults(fn=cmd_log)

    p_st = sub.add_parser("status")
    p_st.add_argument("path", nargs="?", default=".")
    p_st.set_defaults(fn=cmd_status)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
