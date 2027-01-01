#!/usr/bin/env python3
"""Leakage-safe E2E evaluator for horse-racing prompt versions.

Grade A (prospective_strict) predictions are read from the pre-race proof commit,
not from HEAD. This makes post-race edits incapable of changing the scored
prediction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any, Dict, Iterable, List, Optional, Tuple

EPS = 1e-12
VALID_GRADES = {"prospective_strict", "historical_replay", "synthetic"}
GOING_LABELS = ["良", "稍重", "重", "不良"]
PACE_LABELS = ["S", "M", "M-H", "H"]


class ValidationError(Exception):
    pass


def parse_dt(value: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValidationError(f"invalid datetime: {value!r}")
    value = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"invalid ISO datetime: {value}") from exc
    if dt.tzinfo is None:
        raise ValidationError(f"timezone required: {value}")
    return dt


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValidationError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationError(f"invalid JSON: {path}: {exc}") from exc


def git_text(repo_root: Path, commit: str, path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{commit}:{path}"],
        cwd=repo_root,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise ValidationError(
            f"prediction_missing_from_proof_commit: {commit}:{path}: {proc.stderr.strip()}"
        )
    return proc.stdout


def git_commit_time(repo_root: Path, commit: str) -> datetime:
    proc = subprocess.run(
        ["git", "show", "-s", "--format=%cI", commit],
        cwd=repo_root,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ValidationError(f"cannot read proof commit time: {commit}")
    return parse_dt(proc.stdout.strip())



def normalize_formal_v312_for_e2e(prediction: dict) -> dict:
    """Read-only E2E projection of SHA-frozen v3.12/v3.13 formal records.

    The canonical pre-race JSON is NEVER rewritten. Its step1_ranking is in
    horse-number order (not ability rank), so no synthetic winner rank is made.
    Seal times are conservative lower-bound evidence of completed generation.
    Probability calibration is unavailable; do not invent Brier coverage.
    """
    if prediction.get("prompt_version") not in ("v3.12", "v3.13") or prediction.get("stage") != "formal_prestart":
        return prediction
    mark_entries = prediction.get("step1_ranking") or []
    mark_codes = {"◎": "win", "○": "second", "▲": "third"}
    marks = {}
    for horse in mark_entries:
        if not isinstance(horse, dict):
            raise ValidationError("v3.12 STEP1 horse rows must be objects")
        code = mark_codes.get(horse.get("mark"))
        if code:
            if code in marks:
                raise ValidationError("v3.12 duplicate STEP1 mark " + code)
            marks[code] = int(horse["horse_number"])
    if set(marks) != set(mark_codes.values()):
        raise ValidationError("v3.12 STEP1 top three marks are incomplete")
    bets = prediction.get("final_bets")
    if not isinstance(bets, list) or not bets:
        raise ValidationError("v3.12 immutable final_bets missing")
    if len({str(b.get("id")) for b in bets}) != len(bets):
        raise ValidationError("v3.12 duplicate final bet id")
    raw_stamps = [prediction.get("step1_fixed_at"),
                  prediction.get("final_bets_fixed_at"),
                  prediction.get("market_coverage_snapshot_at")]
    if not all(isinstance(v, str) and v for v in raw_stamps):
        raise ValidationError("v3.12 missing immutable seal timestamps")
    last_observed = max((parse_dt(t) for t in raw_stamps)).isoformat()
    projected = dict(prediction)
    projected["generated_at"] = last_observed
    projected["information_cutoff_at"] = last_observed
    projected["marks"] = marks
    projected["bets"] = [{"id": b["id"], "type": b["type"],
                         "selection": b["selection"], "stake_yen": b["stake_yen"]}
                         for b in bets]
    projected["step1_ranking"] = None
    projected["prompt_manifest"] = "e2e_validation/manifests/" + prediction["prompt_version"] + ".json"
    projected["e2e_projection_note"] = (
        "Read-only projection of prestart commit. The manifest is version-resolved; "
        "seal timestamps are not JRA publication times. "
        "Uncalibrated probabilities are not counted as calibration evidence."
    )
    return projected


def normalize_v315_for_e2e(repo_root: Path, publication_commit: str, source_publication_commit: str, prediction: dict) -> dict:
    """Read-only Grade A bridge: pinned v3.13 STEP1 and v3.15 purchased bets."""
    if prediction.get("purchase_strategy_version") != "v3.15":
        return prediction
    source_path = prediction.get("source_prediction_path")
    source_commit = prediction.get("source_prediction_proof")
    source_sha256 = prediction.get("source_prediction_sha256")
    if not all(isinstance(x, str) and x for x in (source_path, source_commit, source_sha256)):
        raise ValidationError("v3.15 missing pinned STEP1 provenance")
    original_bytes = git_text(repo_root, publication_commit, source_path)
    # source_prediction_proof in the frozen v3.15 record is an earlier input/odds
    # snapshot, not the commit that publishes the completed v3.13 source JSON.
    # Independently prove the completed v3.13 JSON was also published prestart.
    if not source_publication_commit:
        raise ValidationError("missing distinct prestart v3.13 prediction publication proof")
    earlier_bytes = git_text(repo_root, source_publication_commit, source_path)
    if original_bytes != earlier_bytes or hashlib.sha256(original_bytes.encode("utf-8")).hexdigest() != source_sha256:
        raise ValidationError("v3.15 source STEP1 differs from prestart SHA-pinned proof")
    source = json.loads(original_bytes)
    if source.get("prompt_version") != "v3.13" or source.get("stage") != "formal_prestart":
        raise ValidationError("v3.15 source must be formal v3.13 STEP1")
    if source.get("race_id") != prediction.get("source_race_id"):
        raise ValidationError("v3.15 source race id mismatch")
    # v3.13's raw step1_ranking is in horse-number order, and some formal
    # records do not embed all three printed marks in its rows. Never infer
    # an ability ranking from row order or reconstruct marks postrace.
    # Read exact top-three marks and final purchase selections from the
    # historical registry sealed in the SAME prestart publication commit.
    registry = json.loads(git_text(repo_root, publication_commit, "docs/data/races.json"))
    historical = [r for r in registry.get("races", [])
                  if r.get("id") == prediction.get("source_race_id")]
    if len(historical) != 1:
        raise ValidationError("v3.15 prestart canonical registry entry absent/duplicate")
    snapshot = historical[0]
    if (snapshot.get("status") != "predicted" or
            snapshot.get("prompt_version") != "v3.13" or
            snapshot.get("e2e_prediction") != prediction.get("_case_prediction_path")):
        raise ValidationError("v3.15 prereace registry provenance mismatch")
    marks = {}
    for key in ("win", "second", "third"):
        value = (snapshot.get("marks") or {}).get(key)
        try:
            marks[key] = int(value.split()[0])
        except (ValueError, AttributeError, IndexError, TypeError) as exc:
            raise ValidationError("v3.15 prestart mark missing: " + key) from exc
    if len(set(marks.values())) != 3:
        raise ValidationError("v3.15 duplicate prestart STEP1 marks")
    frozen = prediction.get("formal_bets")
    if not isinstance(frozen, list) or len(frozen) != prediction.get("ticket_count"):
        raise ValidationError("v3.15 missing/incorrect sealed purchase list")
    # Empty is admissible only for an affirmative prestart PASS, never absent evidence.
    if not frozen:
        if (prediction.get("purchase_decision") != "pass"
                or snapshot.get("purchase_decision") != "pass"
                or prediction.get("total_stake_yen") != 0
                or snapshot.get("total_stake_yen") != 0
                or snapshot.get("final_bets") != []
                or prediction.get("regular_commands") != []
                or snapshot.get("purchase_commands") != []
                or prediction.get("command_count") != 0):
            raise ValidationError("v3.15 empty list without independently sealed zero-ticket pass")
    seen, stake, bets = set(), 0, []
    for i, b in enumerate(frozen, 1):
        typ, sel, cost = b.get("type"), b.get("selection"), b.get("stake_yen")
        if not typ or not isinstance(sel, list) or not sel or not isinstance(cost, int) or cost <= 0 or cost % 100:
            raise ValidationError("v3.15 malformed sealed ticket")
        key = (typ, tuple(sel))
        if key in seen:
            raise ValidationError("v3.15 duplicate sealed ticket")
        seen.add(key)
        stake += cost
        bets.append({"id": f"B{i:02d}", "type": typ, "selection": sel, "stake_yen": cost})
    if stake != prediction.get("total_stake_yen") or stake > 6000:
        raise ValidationError("v3.15 purchase total mismatch or over budget")
    if frozen != snapshot.get("final_bets"):
        raise ValidationError("v3.15 purchased bets not equal prestart canonical registry")
    timestamp = prediction.get("final_bets_fixed_at")
    if timestamp != snapshot.get("final_bets_fixed_at"):
        raise ValidationError("v3.15 seal timestamp differs from prestart canonical registry")
    if parse_dt(timestamp) < parse_dt(snapshot["step1_fixed_at"]):
        raise ValidationError("v3.15 purchase sealed before STEP1")
    out = dict(source)
    out.update({"stage": "e2e_readonly_v315_projection", "marks": marks,
                "bets": bets, "step1_ranking": None,
                "generated_at": timestamp, "information_cutoff_at": timestamp,
                "prompt_manifest": "e2e_validation/manifests/v3.13.json",
                "purchase_strategy_version": "v3.15",
                "verified_no_bet_pass": not frozen,
                "e2e_projection_note": "Prestart v3.13 STEP1 source SHA256, prestart registry marks and exact sealed v3.15 purchases. No changes to historical prediction."})
    return out


def normalize_v316_for_e2e(repo_root: Path, publication_commit: str, source_publication_commit: str, prediction: dict) -> dict:
    """Read-only Grade A v3.16 stake adapter: v3.13 STEP1, v3.15 selections, v3.16 amounts.

    No historical JSON is modified. Independently SHA-verifies the pre-existing
    v3.15 original, rejects any v3.16 ticket selection change, and then applies
    the existing v3.15 strict proof/registry/timestamp checks to final amounts.
    """
    if prediction.get("purchase_strategy_version") != "v3.16":
        return prediction
    if prediction.get("model_version") != "v3.13":
        raise ValidationError("v3.16 must retain original v3.13 ability model")
    prior_path = prediction.get("source_purchase_path")
    prior_sha = prediction.get("source_purchase_sha256")
    prior_proof = prediction.get("source_purchase_proof")
    if not all(isinstance(x, str) and x for x in (prior_path, prior_sha, prior_proof)):
        raise ValidationError("v3.16 missing prior v3.15 origin and SHA proof")
    # The source_purchase_proof is the earlier source-evidence commit, not
    # necessarily the completed v3.15 JSON publication commit.
    if git_commit_time(repo_root, prior_proof) > parse_dt(prediction["final_bets_fixed_at"]):
        raise ValidationError("v3.16 references future v3.15 source evidence")
    prior_bytes = git_text(repo_root, publication_commit, prior_path)
    if hashlib.sha256(prior_bytes.encode("utf-8")).hexdigest() != prior_sha:
        raise ValidationError("v3.16 prior v3.15 original SHA256 mismatch")
    try:
        prior = json.loads(prior_bytes)
    except json.JSONDecodeError as exc:
        raise ValidationError("v3.16 malformed preserved v3.15 original") from exc
    if (prior.get("purchase_strategy_version") != "v3.15" or
            prior.get("model_version") != "v3.13" or
            prior.get("source_race_id") != prediction.get("source_race_id") or
            prior.get("source_prediction_path") != prediction.get("source_prediction_path") or
            prior.get("source_prediction_sha256") != prediction.get("source_prediction_sha256") or
            prior.get("status") != "formal_prestart"):
        raise ValidationError("v3.16 source purchase/model chain mismatch")
    old_bets, new_bets = prior.get("formal_bets"), prediction.get("formal_bets")
    if (not isinstance(old_bets, list) or not isinstance(new_bets, list) or
            len(old_bets) != len(new_bets) or not old_bets):
        raise ValidationError("v3.16 changed prior ticket count")
    for older, newer in zip(old_bets, new_bets):
        if older.get("type") != newer.get("type") or older.get("selection") != newer.get("selection"):
            raise ValidationError("v3.16 must not change v3.15 ticket selections or order")
    if parse_dt(prediction["final_bets_fixed_at"]) < parse_dt(prior["final_bets_fixed_at"]):
        raise ValidationError("v3.16 purchase sealed earlier than original")
    projected = dict(prediction)
    # Existing v3.15 verifier is reused strictly in-memory: v3.13 source SHA,
    # prestart publication proof, historical registry, every line and stake.
    projected["purchase_strategy_version"] = "v3.15"
    out = normalize_v315_for_e2e(repo_root, publication_commit, source_publication_commit, projected)
    out["purchase_strategy_version"] = "v3.16"
    out["e2e_projection_note"] = (
        "Read-only v3.16 formal amounts plus unchanged v3.15 selection set; "
        "original SHA256-pinned v3.13 STEP1 and strict prereace proof. "
        "No source/model/bet updates or retrospective recalibration."
    )
    return out


def load_prediction(
    repo_root: Path,
    spec: dict,
    grade: str,
    cutoff: datetime,
) -> Tuple[dict, dict]:
    path = spec.get("path")
    version = spec.get("version")
    if not path or not version:
        raise ValidationError("prediction spec requires path and version")

    proof = {
        "grade": grade,
        "proof_commit": spec.get("proof_commit"),
        "proof_commit_at": None,
        "read_from_proof_commit": False,
    }

    if grade == "prospective_strict":
        commit = spec.get("proof_commit")
        if not commit:
            raise ValidationError("prospective_strict prediction requires proof_commit")
        commit_at = git_commit_time(repo_root, commit)
        proof["proof_commit_at"] = commit_at.isoformat()
        if commit_at > cutoff:
            raise ValidationError(
                f"proof_commit_after_cutoff: {commit_at.isoformat()} > {cutoff.isoformat()}"
            )
        raw = git_text(repo_root, commit, path)
        try:
            prediction = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"invalid prediction JSON in proof commit: {path}") from exc
        proof["read_from_proof_commit"] = True
    else:
        prediction = read_json(repo_root / path)

    if grade == "prospective_strict" and prediction.get("purchase_strategy_version") in ("v3.15", "v3.16"):
        # Transient marker exists in evaluator memory only; frozen Git bytes are never edited.
        prediction["_case_prediction_path"] = path
        source_commit = spec.get("source_publication_proof_commit")
        if not source_commit or git_commit_time(repo_root, source_commit) > cutoff:
            raise ValidationError("v3.15/v3.16 source publication proof missing or after cutoff")
        if prediction["purchase_strategy_version"] == "v3.16":
            prediction = normalize_v316_for_e2e(repo_root, spec["proof_commit"], source_commit, prediction)
        else:
            prediction = normalize_v315_for_e2e(repo_root, spec["proof_commit"], source_commit, prediction)

    if prediction.get("prompt_version") != version:
        raise ValidationError(
            f"prompt_version_mismatch: spec={version}, prediction={prediction.get('prompt_version')}"
        )

    prediction = normalize_formal_v312_for_e2e(prediction)

    generated_at = parse_dt(prediction.get("generated_at"))
    info_cutoff = parse_dt(prediction.get("information_cutoff_at"))
    if generated_at > cutoff:
        raise ValidationError(
            f"prediction_after_cutoff: {generated_at.isoformat()} > {cutoff.isoformat()}"
        )
    if info_cutoff > cutoff:
        raise ValidationError(
            f"information_after_cutoff: {info_cutoff.isoformat()} > {cutoff.isoformat()}"
        )

    for source in prediction.get("sources", []):
        published_at = source.get("published_at")
        if grade == "prospective_strict" and not published_at:
            raise ValidationError("strict prediction source requires published_at")
        if published_at and parse_dt(published_at) > cutoff:
            raise ValidationError(
                f"information_after_cutoff: source {source.get('name', source.get('url', 'unknown'))}"
            )

    validate_probability_block(prediction.get("probabilities"), prediction)
    validate_distribution(
        prediction.get("track", {}).get("going_probabilities"),
        expected_labels=GOING_LABELS,
        allow_partial=False,
        label="going_probabilities",
    )
    validate_distribution(
        prediction.get("pace", {}).get("probabilities"),
        expected_labels=PACE_LABELS,
        allow_partial=False,
        label="pace_probabilities",
    )

    return prediction, proof


def validate_distribution(
    probs: Optional[dict],
    expected_labels: Optional[List[str]] = None,
    allow_partial: bool = True,
    label: str = "probabilities",
) -> None:
    if probs is None:
        return
    if not isinstance(probs, dict) or not probs:
        raise ValidationError(f"invalid_probability_distribution: {label}")
    if expected_labels is not None and not allow_partial:
        if set(probs) != set(expected_labels):
            raise ValidationError(
                f"invalid_probability_distribution: {label} labels={sorted(probs)} expected={expected_labels}"
            )
    total = 0.0
    for key, value in probs.items():
        if not isinstance(value, (int, float)) or value < 0 or value > 1:
            raise ValidationError(
                f"invalid_probability_distribution: {label}[{key}]={value}"
            )
        total += float(value)
    if abs(total - 1.0) > 0.02:
        raise ValidationError(
            f"invalid_probability_distribution: {label} sum={total:.6f}"
        )


def validate_probability_block(block: Optional[dict], prediction: dict) -> None:
    if block is None:
        return
    if not isinstance(block, dict):
        raise ValidationError("invalid_probability_distribution: probabilities")
    win = block.get("win")
    if win is not None:
        validate_distribution(win, label="win_probabilities")
    top3 = block.get("top3")
    if top3 is not None:
        if not isinstance(top3, dict) or not top3:
            raise ValidationError("invalid_probability_distribution: top3_probabilities")
        for key, value in top3.items():
            if not isinstance(value, (int, float)) or value < 0 or value > 1:
                raise ValidationError(
                    f"invalid_probability_distribution: top3_probabilities[{key}]={value}"
                )
        # Independent top-3 probabilities should sum to roughly 3 for a complete field.
        # Do not hard fail when only a subset is emitted; coverage is handled separately.


def check_manifest(repo_root: Path, prediction: dict) -> dict:
    manifest_path = prediction.get("prompt_manifest")
    if not manifest_path:
        return {"present": False, "valid": False, "reason": "missing_prompt_manifest"}
    manifest = read_json(repo_root / manifest_path)
    if manifest.get("prompt_version") != prediction.get("prompt_version"):
        raise ValidationError(
            f"prompt_version_mismatch: manifest={manifest.get('prompt_version')} prediction={prediction.get('prompt_version')}"
        )
    return {
        "present": True,
        "valid": True,
        "path": manifest_path,
        "component_count": len(manifest.get("components", [])),
    }


def safe_log_loss(prob: float) -> float:
    p = min(max(float(prob), EPS), 1.0)
    return -math.log(p)


def mean_or_none(values: Iterable[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in values if v is not None]
    return round(mean(clean), 6) if clean else None


def rate_or_none(values: Iterable[Optional[float]]) -> Optional[float]:
    value = mean_or_none(values)
    return round(value, 6) if value is not None else None


def eval_probabilities(prediction: dict, result: dict) -> dict:
    block = prediction.get("probabilities") or {}
    finish = [int(x) for x in result["finish_order"]]
    field = [str(x) for x in finish]
    winner = str(finish[0])
    top3 = {str(x) for x in finish[:3]}
    out = {
        "win_brier": None,
        "win_log_loss": None,
        "top3_brier": None,
        "win_probability_coverage": False,
        "top3_probability_coverage": False,
    }

    win = block.get("win")
    if isinstance(win, dict) and all(h in win for h in field):
        probs = [float(win[h]) for h in field]
        labels = [1.0 if h == winner else 0.0 for h in field]
        out["win_brier"] = round(mean((p - y) ** 2 for p, y in zip(probs, labels)), 6)
        out["win_log_loss"] = round(safe_log_loss(float(win[winner])), 6)
        out["win_probability_coverage"] = True

    t3 = block.get("top3")
    if isinstance(t3, dict) and all(h in t3 for h in field):
        probs = [float(t3[h]) for h in field]
        labels = [1.0 if h in top3 else 0.0 for h in field]
        out["top3_brier"] = round(mean((p - y) ** 2 for p, y in zip(probs, labels)), 6)
        out["top3_probability_coverage"] = True
    return out


def evaluate_prediction(prediction: dict, result: dict) -> dict:
    if prediction.get("race_id") != result.get("race_id"):
        raise ValidationError(
            f"race_id_mismatch: prediction={prediction.get('race_id')} result={result.get('race_id')}"
        )
    finish = [int(x) for x in result.get("finish_order", [])]
    if len(finish) < 3 or len(set(finish)) != len(finish):
        raise ValidationError("result.finish_order must contain unique horses and at least 3 finishers")

    marks = prediction.get("marks") or {}
    try:
        mark_win = int(marks["win"])
        mark_second = int(marks["second"])
        mark_third = int(marks["third"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("prediction marks.win/second/third are required integer horse numbers") from exc

    actual_top3 = set(finish[:3])
    mark_top3 = {mark_win, mark_second, mark_third}
    metrics: Dict[str, Any] = {
        "honmei_win": int(mark_win == finish[0]),
        "honmei_top3": int(mark_win in actual_top3),
        "top3_marks_capture": round(len(mark_top3 & actual_top3) / 3.0, 6),
        "winner_in_top3_marks": int(finish[0] in mark_top3),
        "winner_rank": None,
        "winner_mrr": None,
        "stake_yen": None,
        "payout_yen": None,
        "roi_pct": None,
        "going_log_loss": None,
        "pace_log_loss": None,
    }

    ranking = prediction.get("step1_ranking")
    if isinstance(ranking, list):
        ranking_int = [int(x) for x in ranking]
        if finish[0] in ranking_int:
            r = ranking_int.index(finish[0]) + 1
            metrics["winner_rank"] = r
            metrics["winner_mrr"] = round(1.0 / r, 6)

    prob_metrics = eval_probabilities(prediction, result)
    metrics.update(prob_metrics)

    going_probs = prediction.get("track", {}).get("going_probabilities")
    official_going = result.get("official_going")
    if going_probs and official_going in going_probs:
        metrics["going_log_loss"] = round(safe_log_loss(going_probs[official_going]), 6)

    pace_probs = prediction.get("pace", {}).get("probabilities")
    official_pace = result.get("pace_label")
    if pace_probs and official_pace in pace_probs:
        metrics["pace_log_loss"] = round(safe_log_loss(pace_probs[official_pace]), 6)

    bets = prediction.get("bets")
    settlements = result.get("settlements")
    if prediction.get("verified_no_bet_pass") is True and (bets != [] or settlements != {}):
        raise ValidationError("verified no-bet pass requires empty official settlement map")
    if isinstance(bets, list) and isinstance(settlements, dict):
        stake = 0
        payout = 0
        complete = True
        for bet in bets:
            bet_id = str(bet.get("id", ""))
            bet_stake = bet.get("stake_yen")
            if not bet_id or not isinstance(bet_stake, int) or bet_stake < 0:
                complete = False
                break
            if bet_id not in settlements:
                complete = False
                break
            stake += bet_stake
            payout += int(settlements[bet_id])
        if complete:
            metrics["stake_yen"] = stake
            metrics["payout_yen"] = payout
            metrics["roi_pct"] = round((payout / stake * 100.0), 3) if stake else None

    return metrics


def aggregate(entries: List[dict]) -> dict:
    if not entries:
        return {
            "cases": 0,
            "honmei_win_rate": None,
            "honmei_top3_rate": None,
            "top3_marks_capture_rate": None,
            "winner_in_top3_marks_rate": None,
            "winner_mean_rank": None,
            "winner_mrr": None,
            "win_brier": None,
            "win_log_loss": None,
            "top3_brier": None,
            "going_log_loss": None,
            "pace_log_loss": None,
            "stake_yen": 0,
            "payout_yen": 0,
            "roi_pct": None,
            "probability_cases": {"win": 0, "top3": 0},
        }
    m = [x["metrics"] for x in entries]
    stake = sum(x["stake_yen"] for x in m if x["stake_yen"] is not None)
    payout = sum(x["payout_yen"] for x in m if x["payout_yen"] is not None)
    bet_cases = sum(1 for x in m if x["stake_yen"] is not None and x["stake_yen"] > 0)
    return {
        "cases": len(entries),
        "honmei_win_rate": rate_or_none(x["honmei_win"] for x in m),
        "honmei_top3_rate": rate_or_none(x["honmei_top3"] for x in m),
        "top3_marks_capture_rate": mean_or_none(x["top3_marks_capture"] for x in m),
        "winner_in_top3_marks_rate": rate_or_none(x["winner_in_top3_marks"] for x in m),
        "winner_mean_rank": mean_or_none(x["winner_rank"] for x in m),
        "winner_mrr": mean_or_none(x["winner_mrr"] for x in m),
        "win_brier": mean_or_none(x["win_brier"] for x in m),
        "win_log_loss": mean_or_none(x["win_log_loss"] for x in m),
        "top3_brier": mean_or_none(x["top3_brier"] for x in m),
        "going_log_loss": mean_or_none(x["going_log_loss"] for x in m),
        "pace_log_loss": mean_or_none(x["pace_log_loss"] for x in m),
        "stake_yen": stake,
        "payout_yen": payout,
        "roi_pct": round(payout / stake * 100.0, 3) if stake and bet_cases else None,
        "bet_cases": bet_cases,
        "probability_cases": {
            "win": sum(1 for x in m if x["win_probability_coverage"]),
            "top3": sum(1 for x in m if x["top3_probability_coverage"]),
        },
    }


def paired_comparison(entries: List[dict], config: dict) -> dict:
    baseline = config.get("baseline_version")
    candidate = config.get("candidate_version")
    min_cases = int(config.get("minimum_strict_shared_cases", 20))
    if not baseline or not candidate:
        return {
            "baseline": baseline,
            "candidate": candidate,
            "state": "waiting_for_candidate",
            "strict_shared_cases": 0,
            "minimum_strict_shared_cases": min_cases,
            "deltas_candidate_minus_baseline": {},
        }

    strict_grades = set(config.get("strict_grades", ["prospective_strict"]))
    by_race: Dict[str, Dict[str, dict]] = defaultdict(dict)
    for entry in entries:
        if entry["grade"] in strict_grades:
            by_race[entry["race_id"]][entry["version"]] = entry
    shared = [
        pair for pair in by_race.values() if baseline in pair and candidate in pair
    ]

    def delta(metric: str) -> Optional[float]:
        values = []
        for pair in shared:
            b = pair[baseline]["metrics"].get(metric)
            c = pair[candidate]["metrics"].get(metric)
            if b is not None and c is not None:
                values.append(float(c) - float(b))
        return round(mean(values), 6) if values else None

    state = "ready_for_review" if len(shared) >= min_cases else "insufficient_data"
    return {
        "baseline": baseline,
        "candidate": candidate,
        "state": state,
        "strict_shared_cases": len(shared),
        "minimum_strict_shared_cases": min_cases,
        "deltas_candidate_minus_baseline": {
            "honmei_win": delta("honmei_win"),
            "honmei_top3": delta("honmei_top3"),
            "top3_marks_capture": delta("top3_marks_capture"),
            "winner_in_top3_marks": delta("winner_in_top3_marks"),
            "win_brier": delta("win_brier"),
            "win_log_loss": delta("win_log_loss"),
            "top3_brier": delta("top3_brier"),
            "roi_pct_per_case": delta("roi_pct"),
        },
        "note": "Lower is better for Brier/log loss; higher is better for hit/capture/ROI metrics.",
    }


def discover_cases(cases_dir: Path) -> List[Path]:
    if not cases_dir.exists():
        return []
    return sorted(cases_dir.rglob("case.json"))


def run(repo_root: Path, cases_dir: Path, config_path: Path) -> dict:
    config = read_json(config_path)
    case_paths = discover_cases(cases_dir)
    entries: List[dict] = []
    errors: List[dict] = []

    for case_path in case_paths:
        try:
            case = read_json(case_path)
            grade = case.get("grade")
            if grade not in VALID_GRADES:
                raise ValidationError(f"invalid grade: {grade}")
            cutoff = parse_dt(case.get("cutoff_at"))
            result_path = case.get("result_path")
            if not result_path:
                raise ValidationError("case.result_path is required")
            result = read_json(repo_root / result_path)
            if result.get("race_id") != case.get("race_id"):
                raise ValidationError(
                    f"race_id_mismatch: case={case.get('race_id')} result={result.get('race_id')}"
                )
            result_at = result.get("official_result_at")
            if result_at and parse_dt(result_at) <= cutoff and grade != "synthetic":
                raise ValidationError("official result timestamp must be after cutoff")

            for spec in case.get("predictions", []):
                try:
                    prediction, proof = load_prediction(repo_root, spec, grade, cutoff)
                    if prediction.get("race_id") != case.get("race_id"):
                        raise ValidationError(
                            f"race_id_mismatch: case={case.get('race_id')} prediction={prediction.get('race_id')}"
                        )
                    manifest = check_manifest(repo_root, prediction)
                    metrics = evaluate_prediction(prediction, result)
                    entries.append(
                        {
                            "race_id": case["race_id"],
                            "date": case.get("date"),
                            "venue": case.get("venue"),
                            "surface": case.get("surface"),
                            "race": case.get("race"),
                            "grade": grade,
                            "version": spec["version"],
                            "prediction_path": spec["path"],
                            "proof": proof,
                            "manifest": manifest,
                            "metrics": metrics,
                        }
                    )
                except ValidationError as exc:
                    errors.append(
                        {
                            "case": str(case_path.relative_to(repo_root)),
                            "race_id": case.get("race_id"),
                            "version": spec.get("version"),
                            "grade": grade,
                            "error": str(exc),
                        }
                    )
        except ValidationError as exc:
            errors.append(
                {
                    "case": str(case_path.relative_to(repo_root)),
                    "race_id": None,
                    "version": None,
                    "grade": None,
                    "error": str(exc),
                }
            )

    by_version: Dict[str, List[dict]] = defaultdict(list)
    strict_by_version: Dict[str, List[dict]] = defaultdict(list)
    strict_grades = set(config.get("strict_grades", ["prospective_strict"]))
    for entry in entries:
        by_version[entry["version"]].append(entry)
        if entry["grade"] in strict_grades:
            strict_by_version[entry["version"]].append(entry)

    strict_race_ids = {
        entry["race_id"] for entry in entries if entry["grade"] in strict_grades
    }
    historical_race_ids = {
        entry["race_id"] for entry in entries if entry["grade"] == "historical_replay"
    }
    synthetic_race_ids = {
        entry["race_id"] for entry in entries if entry["grade"] == "synthetic"
    }

    status = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": config.get("mode", "report_only"),
        "case_counts": {
            "strict": len(strict_race_ids),
            "historical_replay": len(historical_race_ids),
            "synthetic": len(synthetic_race_ids),
            "prediction_entries": len(entries),
        },
        "versions": {
            version: {
                "all_non_synthetic": aggregate(
                    [e for e in version_entries if e["grade"] != "synthetic"]
                ),
                "strict": aggregate(strict_by_version.get(version, [])),
            }
            for version, version_entries in sorted(by_version.items())
        },
        "comparison": paired_comparison(entries, config),
        "coverage": {
            "strict_probability_win_cases": sum(
                1
                for e in entries
                if e["grade"] in strict_grades
                and e["metrics"]["win_probability_coverage"]
            ),
            "strict_probability_top3_cases": sum(
                1
                for e in entries
                if e["grade"] in strict_grades
                and e["metrics"]["top3_probability_coverage"]
            ),
            "strict_bet_cases": sum(
                1
                for e in entries
                if e["grade"] in strict_grades
                and e["metrics"]["stake_yen"] is not None
                and e["metrics"]["stake_yen"] > 0
            ),
        },
        "errors": errors,
        "entries": entries,
        "interpretation": {
            "strict_only_for_promotion": True,
            "historical_replay_is_supporting_only": True,
            "synthetic_excluded_from_real_performance": True,
            "automatic_promotion": False,
        },
    }
    return status


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="e2e_validation/cases")
    parser.add_argument("--config", default="e2e_validation/config.json")
    parser.add_argument("--output", default="docs/data/e2e_status.json")
    parser.add_argument(
        "--allow-errors",
        action="store_true",
        help="Write report but return success even when validation errors exist.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    status = run(repo_root, repo_root / args.cases, repo_root / args.config)
    output = repo_root / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0 if args.allow_errors or not status["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
