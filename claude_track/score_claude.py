"""Score claude_track predictions against the shared official results. Pure functions + a small CLI."""
from __future__ import annotations
import argparse, json, math
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAUDE_RESULTS = ROOT / "claude_track/results"
DEFAULT_RESULTS = ROOT / "e2e_validation/results"
ORDERED = {"馬単", "三連単"}
MARKS = ["◎", "○", "▲", "△", "×"]
VENUE_CODES = {"01": "札幌", "02": "函館", "03": "福島", "04": "新潟", "05": "東京", "06": "中山", "07": "中京", "08": "京都", "09": "阪神", "10": "小倉"}


def bet_key(btype: str, selection: list[int]) -> str:
    sel = list(selection) if btype in ORDERED else sorted(selection)
    return "-".join(str(x) for x in sel)


def settle_bet(bet: dict, result: dict) -> dict:
    pay = (result.get("official_payouts_yen_per_100") or {}).get(bet["type"], {})
    per100 = pay.get(bet_key(bet["type"], bet["selection"]))
    stake = int(bet["stake_yen"])
    payout = int(per100 * stake / 100) if per100 else 0
    return {"type": bet["type"], "selection": bet["selection"], "stake_yen": stake, "hit": bool(per100), "payout_yen": payout}


def is_prospective(pred: dict, result: dict) -> bool:
    try:
        gen = datetime.fromisoformat(pred["generated_at"])
        start = datetime.fromisoformat(result["scheduled_start_at"])
        return gen < start and not pred.get("odds_seen_before_step1", False) is True
    except Exception:
        return False


def score_prediction(pred: dict, result: dict) -> dict:
    order = result["finish_order"]
    top3 = order[:3]
    horses = pred.get("horses", [])
    out = {"race_id": pred["race_id"], "prospective": is_prospective(pred, result)}
    marked = {h["no"]: h.get("mark") for h in horses if h.get("mark")}
    honmei = next((n for n, m in marked.items() if m == "◎"), None)
    out["honmei_no"] = honmei
    out["honmei_win"] = honmei == order[0] if honmei else None
    out["honmei_top3"] = honmei in top3 if honmei else None
    out["marked_in_top3"] = sum(1 for n, m in marked.items() if m in ("◎", "○", "▲") and n in top3)
    probs = {h["no"]: h.get("win_prob") for h in horses if h.get("win_prob") is not None}
    if probs and len(probs) == len(horses) and order[0] in probs:
        s = sum(probs.values())
        p = {n: max(v / s, 1e-6) for n, v in probs.items()}
        out["log_loss"] = -math.log(p[order[0]])
        out["brier"] = sum((p[n] - (1.0 if n == order[0] else 0.0)) ** 2 for n in p)
    else:
        out["log_loss"] = out["brier"] = None
    bets = pred.get("bets", [])
    if bets and "bets_generated_at" in pred:
        try:
            if not datetime.fromisoformat(pred["bets_generated_at"]) < datetime.fromisoformat(result["scheduled_start_at"]):
                bets = []
        except Exception:
            bets = []
    sets = [settle_bet(b, result) for b in bets]
    out["bets"] = sets
    out["stake_yen"] = sum(b["stake_yen"] for b in sets)
    out["payout_yen"] = sum(b["payout_yen"] for b in sets)
    return out


THEORY_START = "2026-12-20"   # この日の予想から理論の印入り（PR #513、共通手順書 shared-v1.4。ChatGPT の予想も同時に変わった）


def theory_applied(pred: dict | None) -> bool:
    """その予想の補助データで理論の印が実際に計算されたか（2026-12-20 は scipy 不足で計算できず倍率1.0だった）"""
    sf = (pred or {}).get("step1_factors") or {}
    if sf.get("theory_note"):          # 予想の保存時に「計算できない」と記録されていれば、その後に補助データを作り直しても印なし
        return False
    if "theory_version" in sf:         # 予想自身に理論の版が記録されていれば、それで決める（2026-12-20 の作り直し〜）
        return bool(sf.get("theory_version"))
    f = sf.get("file")
    if not f:
        return False
    path = Path(__file__).resolve().parents[1] / f
    if not path.is_file():
        return False
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    return bool(d.get("theory_version")) and not d.get("theory_note")


def theory_era(date: str, pred: dict | None = None) -> str:
    """境目：THEORY_START 以降で、かつ理論の印が実際に入った予想だけ theory_v1（pred を渡さないときは日付だけ）"""
    if (date or "") < THEORY_START:
        return "pre_theory"
    return "theory_v1" if pred is None or theory_applied(pred) else "pre_theory_fallback"


def aggregate(entries: list[dict]) -> dict:
    ent = [e for e in entries if e["prospective"]]
    def mean(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs) if xs else None
    stake = sum(e["stake_yen"] for e in ent); pay = sum(e["payout_yen"] for e in ent)
    by_type: dict[str, dict] = {}
    for e in ent:
        for b in e["bets"]:
            t = by_type.setdefault(b["type"], {"bets": 0, "hits": 0, "stake_yen": 0, "payout_yen": 0})
            t["bets"] += 1; t["hits"] += int(b["hit"]); t["stake_yen"] += b["stake_yen"]; t["payout_yen"] += b["payout_yen"]
    return {"races": len(ent), "excluded_not_prospective": len(entries) - len(ent),
            "honmei_win_rate": mean([None if e["honmei_win"] is None else float(e["honmei_win"]) for e in ent]),
            "honmei_top3_rate": mean([None if e["honmei_top3"] is None else float(e["honmei_top3"]) for e in ent]),
            "avg_marked_in_top3": mean([e["marked_in_top3"] for e in ent]),
            "log_loss": mean([e["log_loss"] for e in ent]), "brier": mean([e["brier"] for e in ent]),
            "stake_yen": stake, "payout_yen": pay, "roi": (pay / stake) if stake else None, "by_bet_type": by_type}


def resolve_result(race_id: str, results_dir: Path):
    """Result file for a Claude race id. Accepts ChatGPT's slug (file exists) or '<date>-<venue_code>-11'."""
    own = CLAUDE_RESULTS / f"{race_id}.json"      # Claude's own capture (fetch_results.py) comes first
    if own.exists() and results_dir == DEFAULT_RESULTS:
        return own
    direct = results_dir / f"{race_id}.json"
    if direct.exists():
        return direct
    parts = race_id.split("-")
    if len(parts) == 5 and parts[3] in VENUE_CODES and parts[4] == "11":  # YYYY-MM-DD-VV-11（ChatGPTの結果は11Rだけ）
        date, venue = "-".join(parts[:3]), VENUE_CODES[parts[3]]
        for f in sorted(results_dir.glob(f"{date}-*.json")):
            r = json.loads(f.read_text(encoding="utf-8"))
            if r.get("date") == date and r.get("venue") == venue:
                return f
    return None


def _when(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _start_at(step1s: list[tuple[Path, dict]], pred_dir: Path):
    """発走時刻：STEP1 が読んだ出馬表（input_file）の start_at。予想より前に保存された事実なので、結果を見ずに決まる"""
    root = pred_dir.resolve().parents[1]
    for _, p in step1s:
        f = p.get("input_file")
        for base in (root, ROOT):
            if f and (base / f).is_file():
                try:
                    return _when(json.loads((base / f).read_text(encoding="utf-8")).get("start_at"))
                except Exception:
                    pass
    return None


def _official(items: list[tuple[Path, dict]], start):
    """正式の版（2026-12-20〜 ユーザー決定）：発走前に保存した版のうち一番新しいもの。発走前の版が無ければ最初の版"""
    if not items:
        return None
    if start is not None:
        before = [x for x in items if (_when(x[1].get("generated_at")) or start) < start]
        if before:
            return before[-1]
    return items[0]


REVISION_FIELDS = ("revision_reason", "revision_method", "reviser_saw_odds_elsewhere")


def _judgment_text(reason: str) -> str:
    """根拠の文から、補助データの計算で決まる部分（理論の印・補正の値）を除いた残り＝判断の部分"""
    import re
    r = re.sub(r"理論の印：[^。]*", "", reason or "")
    r = re.sub(r"補正 mult_total=[^。]*?を掛けた", "", r)
    return r


def revision_problem(rev: dict, base: dict | None) -> str | None:
    """STEP1 の改訂が正式になれる条件（2026-12-21 追加）。満たさなければ理由を返す。
    ①理由・作り方・改訂者が当日のオッズを見たかの3つを記録している ②改訂元が同じレースの先の版にある
    ③判断（印・能力・複勝率・根拠の文）が改訂元と同じ＝補助データの作り直しなどに伴う計算での直しだけ"""
    miss = [k for k in REVISION_FIELDS if k not in rev or rev.get(k) in (None, "")]
    if miss or not isinstance(rev.get("reviser_saw_odds_elsewhere"), bool):
        return "記録が欠けている: " + ",".join(miss or ["reviser_saw_odds_elsewhere(真偽値でない)"])
    if base is None:
        return "改訂元（revision_of）が先の版に無い"
    bh = {h["no"]: h for h in base.get("horses", [])}
    rh = {h["no"]: h for h in rev.get("horses", [])}
    if set(bh) != set(rh):
        return "出走馬が改訂元と違う"
    for no, h in rh.items():
        b = bh[no]
        for k in ("mark", "ability", "top3_prob"):
            if h.get(k) != b.get(k):
                return f"{no}番の {k} が改訂元と違う（判断の変更）"
        if _judgment_text(h.get("reason", "")) != _judgment_text(b.get("reason", "")):
            return f"{no}番の根拠の判断が改訂元と違う"
    return None


def _eligible_step1(items: list[tuple[Path, dict]], pred_dir: Path) -> tuple[list, list]:
    """最初の版はいつも候補。2つ目以降は revision_problem が無い版だけ候補"""
    ok, rejected = [], []
    for i, (f, p) in enumerate(items):
        if i == 0:
            ok.append((f, p)); continue
        ref = str(p.get("revision_of") or "")
        base = next((q for g, q in ok if ref and ref.endswith(f"{g.parent.name}/{g.name}")), None)
        why = revision_problem(p, base)
        if why:
            rejected.append({"file": str(f.relative_to(pred_dir)), "reason": why})
        else:
            ok.append((f, p))
    return ok, rejected


def load_race_files(pred_dir: Path) -> dict:
    """{race_id: {'step1','step2','files','official_files','revised'}}。
    正式の版＝各段階で「発走前に保存した一番新しい版」（2026-12-20〜。それまでは全レース1版だけなので結果は同じ）。
    ただし STEP1 の改訂は revision_problem の条件（記録3つ・判断を変えない計算での直しだけ）を満たす版だけ（2026-12-21〜）。
    保存済みの版は消さず・書き換えず、すべて files に残す。STEP2 は正式の STEP1 を指す版を優先する。"""
    raw: dict = {}
    for f in sorted(pred_dir.glob("*/*.json")):
        p = json.loads(f.read_text(encoding="utf-8"))
        stage = p.get("stage") or ("step1" if p.get("horses") else "step2")
        slot = raw.setdefault(p["race_id"], {"step1": [], "step2": [], "files": []})
        slot["files"].append(str(f.relative_to(pred_dir)))
        slot[stage].append((f, p))
        if stage == "step1" and p.get("bets"):   # legacy combined file
            slot["step2"].append((f, {"bets": p["bets"], "generated_at": p["generated_at"], "step1_file": None, "_legacy_of": str(f)}))
    out: dict = {}
    for rid, r in raw.items():
        r["step1"].sort(key=lambda x: (x[1].get("generated_at") or "", x[0].name))
        r["step2"].sort(key=lambda x: (x[1].get("generated_at") or "", x[0].name))
        start = _start_at(r["step1"], pred_dir)
        cand, rejected = _eligible_step1(r["step1"], pred_dir)
        s1 = _official(cand, start)
        s2 = None
        if s1 is not None:
            mine = [x for x in r["step2"] if x[1].get("_legacy_of") == str(s1[0])
                    or (x[1].get("step1_file") or "").endswith(f"{rid}/{s1[0].name}")]
            s2 = _official(mine, start)
        if s2 is None:
            # step1_file を持たない古い形式の STEP2 だけ、従来どおり組ませる（別の STEP1 を指す STEP2 は組ませない）
            s2 = _official([x for x in r["step2"] if not x[1].get("_legacy_of") and not x[1].get("step1_file")], start)
        if s2 is not None and s2[1].get("_legacy_of"):
            s2 = (s2[0], {k: v for k, v in s2[1].items() if k not in ("_legacy_of", "step1_file")})
        out[rid] = {"step1": s1[1] if s1 else None, "step2": s2[1] if s2 else None, "files": r["files"],
                    "official_files": [str(x[0].relative_to(pred_dir)) for x in (s1, s2) if x is not None],
                    "rejected_revisions": rejected,
                    "revised": len(r["step1"]) > 1 or len([x for x in r["step2"] if not x[1].get("_legacy_of")]) > 1}
    return out


def run(pred_dir: Path, results_dir: Path) -> dict:
    entries = []
    for rid, slot in load_race_files(pred_dir).items():
        rf = resolve_result(rid, results_dir)
        if rf is None or slot["step1"] is None:
            continue
        pred = dict(slot["step1"])
        pred["bets"] = []
        if slot["step2"]:
            pred["bets"] = slot["step2"].get("bets", [])
            pred["bets_generated_at"] = slot["step2"].get("generated_at")
        e = score_prediction(pred, json.loads(rf.read_text(encoding="utf-8")))
        e["prediction_files"] = slot["files"]; e["official_files"] = slot["official_files"]; e["revised"] = slot["revised"]; e["result_file"] = rf.name
        e["theory_era"] = theory_era(pred.get("date") or rid[:10], pred)
        entries.append(e)
    summary = aggregate(entries)
    # 理論の印の境目（12/20〜）で分けた集計。w の見直し・ChatGPT との比較はこの区切りで並べる
    summary["by_theory_era"] = {era: aggregate([e for e in entries if e["theory_era"] == era]) for era in ("pre_theory", "pre_theory_fallback", "theory_v1")}
    summary["theory_start"] = THEORY_START
    return {"schema_version": 1, "predictor": "claude", "summary": summary, "races": entries}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", type=Path, default=ROOT / "claude_track/predictions")
    ap.add_argument("--results", type=Path, default=ROOT / "e2e_validation/results")
    ap.add_argument("--out", type=Path, default=ROOT / "claude_track/status_v1.json")
    a = ap.parse_args(argv)
    res = run(a.predictions, a.results)
    a.out.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    s = res["summary"]; print(f"claude_track: races={s['races']} excluded={s['excluded_not_prospective']} roi={s['roi']}")


if __name__ == "__main__":
    main()
