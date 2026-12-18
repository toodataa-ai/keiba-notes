"""大規模探索 v3：馬の全出走履歴（非公開 data_v2 の horses_*.jsonl）と結果ページから、候補の材料を作る（研究のみ）。

漏れ防止の決まり（v1 と同じ）：
- 馬の履歴は「そのレースの日より前」の出走だけを使う（同じ日の出走も使わない）。
- 今回のレースの記録から使うのは、朝に出馬表で分かるもの（斤量・馬番・枠・騎手・頭数・条件）だけ。当日の馬体重は使わない。
- 関係者の A/E は、前日までのレース結果だけで数える（その日の全レースの材料を作り終えてから記録を進める）。
- 馬主・生産者・血統は馬のページの固定の情報。
"""
from __future__ import annotations

import bisect
import collections
import glob
import json
import math
import re
from pathlib import Path

from market_residual_v1.features import ALL_NAMES, LABELS, State, clean_rows, lae, market_probs, morning_wet_map
from trends_v1.parse import klass

JRA = {"札幌", "函館", "福島", "新潟", "東京", "中山", "中京", "京都", "阪神", "小倉"}
KL = {"新馬": 0, "未勝利": 0, "1勝": 1, "2勝": 2, "3勝": 3, "OP・重賞": 4}

NEW = [
    # 馬の近走（履歴から）
    ("starts_all", "通算出走数（対数）"),
    ("days_since", "前走からの日数（対数、初出走は0）"),
    ("first_start", "初出走"),
    ("long_rest", "前走から180日以上"),
    ("prev_margin", "前走の着差（秒、勝ちは負、−2〜5で切る）"),
    ("margin_best5", "直近5走の最小着差"),
    ("margin_mean3", "直近3走の着差の平均"),
    ("prev_fin_pct", "前走の着順の位置（0=1着〜1=最下位）"),
    ("prev_vs_pop", "前走の人気との差（人気の位置−着順の位置。正＝人気より好走）"),
    ("vs_pop_mean3", "直近3走の人気との差の平均"),
    ("prev_logodds", "前走の単勝オッズ（対数）"),
    ("prev_early_pos", "前走の最初のコーナーの位置（0=先頭）"),
    ("early_pos_mean3", "直近3走の最初のコーナーの位置の平均"),
    ("pos_gain_prev", "前走の最初→最後のコーナーで上げた位置"),
    ("prev_last3f", "前走の上がり3F（秒、芝ダ・距離帯の平均との差）"),
    ("class_up", "クラスが上がった（前走より）"),
    ("class_down", "クラスが下がった"),
    ("dist_change", "距離の変化（今回−前走、100m単位）"),
    ("surface_change", "芝ダが前走と違う"),
    ("venue_same", "前走と同じ競馬場"),
    ("carried_change", "斤量の変化（今回−前走）"),
    ("carried", "斤量（今回、55kgとの差）"),
    ("jockey_change", "騎手が前走と違う"),
    ("course_win_rate", "同じ競馬場×芝ダでの勝率（縮小つき）"),
    ("dist_fit", "同じ距離帯での着順の位置−全体（正＝得意）"),
    ("surface_fit", "同じ芝ダでの着順の位置−全体（正＝得意）"),
    ("win_rate", "通算勝率（縮小つき）"),
    ("top3_rate", "通算3着内率（縮小つき）"),
    ("bw_trend", "前走の馬体重の増減（kg）"),
    ("nar_runs", "地方での出走数（対数）"),
    ("age_months", "月齢（今回の日−誕生日、月）"),
    ("female", "牝馬"),
    # 関係者の A/E（前日まで）
    ("jt_ae", "騎手×調教師のA/E"),
    ("jv_ae", "騎手×競馬場のA/E"),
    ("sd_ae", "父×距離帯のA/E"),
    ("dms_ae", "母の父×芝ダのA/E"),
    ("owner_ae", "馬主のA/E"),
    ("breeder_ae", "生産者のA/E"),
    ("dam_ae", "母（兄弟姉妹）のA/E"),
    # レースの条件（市場の偏りを見るため。オッズとの掛け合わせは GBM に任せる）
    ("field_size", "頭数"),
    ("frame_pct", "馬番の位置（0=最内）"),
    ("class_level", "クラス（新馬・未勝利=0〜OP=4）"),
    ("dist_k", "距離（km）"),
    ("is_turf", "芝"),
    ("month_sin", "月（sin）"),
    ("month_cos", "月（cos）"),
    ("morning_wet_f", "朝の馬場が道悪"),
]
V3_NAMES = ALL_NAMES + [k for k, _ in NEW]
LABELS3 = dict(LABELS, **dict(NEW))


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _margin(s):
    v = _f(str(s).replace("+", "")) if s not in (None, "") else None
    return None if v is None else max(-2.0, min(5.0, v))


def _pass(s):
    if not s:
        return []
    return [int(x) for x in re.findall(r"\d+", str(s))]


KEEP = ("date", "code", "race", "venue", "surface", "dist", "heads", "finish", "jockey_id", "carried", "ninki", "odds",
        "body_weight_diff", "margin", "passing", "last3f")


def _band(d):
    return 0 if d <= 1400 else 1 if d <= 1800 else 2 if d <= 2200 else 3


def load_horses(data_dir: Path):
    """馬ID -> {sire, damsire, dam, owner, breeder, birth, sex, runs(日付順)}。読むのは研究に要る項目だけ。"""
    out = {}
    for f in sorted(glob.glob(str(Path(data_dir) / "horses_*.jsonl"))):
        for line in open(f, encoding="utf-8"):
            h = json.loads(line)
            ped = h.get("ped") or {}
            prof = h.get("profile") or {}
            runs = []
            for r in h.get("history") or []:
                if not r.get("date"):
                    continue
                runs.append({k: r.get(k) for k in KEEP})
            runs.sort(key=lambda r: r["date"])
            out[h["id"]] = {"sire": ped.get("sire"), "dam": ped.get("dam"), "damsire": ped.get("dam_sire") or ped.get("damsire"),
                            "owner": prof.get("馬主"), "breeder": prof.get("生産者"), "birth": h.get("birth"), "sex": h.get("sex"),
                            "runs": runs, "dates": [r["date"] for r in runs]}
    return out


class L3State:
    """関係者の A/E（前日まで）と、上がり3Fの基準（前日まで）"""

    def __init__(self, horses):
        self.h = horses
        self.ae = collections.defaultdict(lambda: [0.0, 0.0])
        self.l3 = collections.defaultdict(lambda: [0.0, 0])   # (芝ダ, 距離帯) -> [合計, 件数]
        self.last_date = None

    def keys(self, race, r):
        hm = self.h.get(r["horse"]) or {}
        surf, band = race["surface"], _band(race["dist"])
        return {
            "jt_ae": ("jt", r.get("jockey"), r.get("trainer")) if r.get("jockey") and r.get("trainer") else None,
            "jv_ae": ("jv", r.get("jockey"), race["venue"]) if r.get("jockey") else None,
            "sd_ae": ("sd", hm.get("sire"), band) if hm.get("sire") else None,
            "dms_ae": ("dms", hm.get("damsire"), surf) if hm.get("damsire") else None,
            "owner_ae": ("ow", hm.get("owner")) if hm.get("owner") else None,
            "breeder_ae": ("br", hm.get("breeder")) if hm.get("breeder") else None,
            "dam_ae": ("dam", hm.get("dam")) if hm.get("dam") else None,
        }

    def update(self, date, day_races):
        for race, rows in day_races:
            rs = clean_rows(rows)
            if not rs:
                continue
            for r, p in zip(rs, market_probs(rs)):
                w = 1.0 if r["finish"] == 1 else 0.0
                for k in self.keys(race, r).values():
                    if k:
                        self.ae[k][0] += w; self.ae[k][1] += p
            for r in rows:
                if r.get("last3"):
                    c = self.l3[(race["surface"], _band(race["dist"]))]; c[0] += r["last3"]; c[1] += 1
        self.last_date = date


def horse_feats(hm, race, r, l3base):
    """馬の履歴（そのレースの日より前だけ）から近走の材料。"""
    d = race["date"]
    if not hm:
        return {"first_start": 1.0}
    k = bisect.bisect_left(hm["dates"], d)          # d より前の出走だけ（同じ日は含めない）
    past = hm["runs"][:k]
    cur = next((x for x in hm["runs"][k:] if x.get("code") == race["code"]), None)   # 今回の出走（朝に分かる斤量だけ使う）
    jra = [x for x in past if x.get("venue") in JRA and x.get("surface") in ("芝", "ダート")]
    nar = [x for x in past if x.get("venue") not in JRA]
    o = {}
    o["starts_all"] = math.log1p(len(past))
    o["nar_runs"] = math.log1p(len(nar))
    b = hm.get("birth")
    if b and len(b) >= 10:
        o["age_months"] = (int(d[:4]) - int(b[:4])) * 12 + int(d[5:7]) - int(b[5:7])
    o["female"] = 1.0 if (hm.get("sex") or "") .startswith("牝") else 0.0
    if cur and _f(cur.get("carried")):
        o["carried"] = _f(cur["carried"]) - 55.0
    if not past:
        o["first_start"] = 1.0
        return o
    p = past[-1]
    from datetime import date as _d
    gap = (_d.fromisoformat(d) - _d.fromisoformat(p["date"])).days
    o["days_since"] = math.log1p(max(0, gap))
    o["long_rest"] = 1.0 if gap >= 180 else 0.0
    if cur and _f(cur.get("carried")) and _f(p.get("carried")):
        o["carried_change"] = _f(cur["carried"]) - _f(p["carried"])
    if p.get("jockey_id") and r.get("jockey"):
        o["jockey_change"] = 1.0 if str(p["jockey_id"]).zfill(5) != str(r["jockey"]).zfill(5) else 0.0
    if p.get("body_weight_diff") is not None:
        o["bw_trend"] = max(-20.0, min(20.0, float(p["body_weight_diff"])))
    o["venue_same"] = 1.0 if p.get("venue") == race["venue"] else 0.0
    o["surface_change"] = 1.0 if p.get("surface") in ("芝", "ダート") and p.get("surface") != race["surface"] else 0.0
    if p.get("dist"):
        o["dist_change"] = (race["dist"] - p["dist"]) / 100.0
    pk = KL.get(klass(p.get("race") or "")) if p.get("race") else None
    ck = KL.get(race.get("klass"))
    if pk is not None and ck is not None and p.get("venue") in JRA:
        o["class_up"] = 1.0 if ck > pk else 0.0
        o["class_down"] = 1.0 if ck < pk else 0.0
    if _f(p.get("odds")):
        o["prev_logodds"] = math.log(_f(p["odds"]))

    def fin_pct(x):
        return (x["finish"] - 1) / max(1, (x.get("heads") or 2) - 1) if isinstance(x.get("finish"), int) and x.get("heads") else None

    def vs_pop(x):
        fp = fin_pct(x)
        if fp is None or not isinstance(x.get("ninki"), int):
            return None
        return (x["ninki"] - 1) / max(1, x["heads"] - 1) - fp

    def early(x):
        ps = _pass(x.get("passing"))
        return (ps[0] - 1) / max(1, (x.get("heads") or 2) - 1) if ps and x.get("heads") else None

    m = [_margin(x.get("margin")) for x in jra]
    m = [v for v in m if v is not None]
    if jra and _margin(jra[-1].get("margin")) is not None and jra[-1] is p:
        o["prev_margin"] = _margin(p.get("margin"))
    if m:
        o["margin_best5"] = min(m[-5:])
        o["margin_mean3"] = sum(m[-3:]) / len(m[-3:])
    if fin_pct(p) is not None:
        o["prev_fin_pct"] = fin_pct(p)
    vp = [v for v in (vs_pop(x) for x in jra[-3:]) if v is not None]
    if vs_pop(p) is not None:
        o["prev_vs_pop"] = vs_pop(p)
    if vp:
        o["vs_pop_mean3"] = sum(vp) / len(vp)
    if early(p) is not None:
        o["prev_early_pos"] = early(p)
        ps = _pass(p.get("passing"))
        o["pos_gain_prev"] = (ps[0] - ps[-1]) / max(1, p["heads"] - 1)
    ev = [v for v in (early(x) for x in jra[-3:]) if v is not None]
    if ev:
        o["early_pos_mean3"] = sum(ev) / len(ev)
    if _f(p.get("last3f")) and p.get("surface") in ("芝", "ダート") and p.get("dist"):
        base = l3base.get((p["surface"], _band(p["dist"])))
        if base and base[1] >= 50:
            o["prev_last3f"] = max(-3.0, min(3.0, base[0] / base[1] - _f(p["last3f"])))
    # 実績（縮小つき）
    wins = sum(1 for x in jra if x.get("finish") == 1)
    top3 = sum(1 for x in jra if isinstance(x.get("finish"), int) and x["finish"] <= 3)
    n = len(jra)
    o["win_rate"] = (wins + 0.08 * 5) / (n + 5)
    o["top3_rate"] = (top3 + 0.25 * 5) / (n + 5)
    cv = [x for x in jra if x.get("venue") == race["venue"] and x.get("surface") == race["surface"]]
    o["course_win_rate"] = (sum(1 for x in cv if x.get("finish") == 1) + 0.08 * 3) / (len(cv) + 3)
    allp = [fin_pct(x) for x in jra if fin_pct(x) is not None]
    if allp:
        mu = sum(allp) / len(allp)
        db = [fin_pct(x) for x in jra if fin_pct(x) is not None and x.get("dist") and _band(x["dist"]) == _band(race["dist"])]
        sb = [fin_pct(x) for x in jra if fin_pct(x) is not None and x.get("surface") == race["surface"]]
        if db:
            o["dist_fit"] = mu - (sum(db) + 2 * mu) / (len(db) + 2)
        if sb:
            o["surface_fit"] = mu - (sum(sb) + 2 * mu) / (len(sb) + 2)
    return o


def build_rows_v3(races, state: State, horses, since="2019-01-01"):
    """[(日付, コード, X(V3_NAMES の順), log市場確率, 勝ち馬index, race, rows)]"""
    races = [(a, b) for a, b in races if a["surface"] in ("芝", "ダート")]
    races.sort(key=lambda t: (t[0]["date"], t[0]["code"]))
    mw = morning_wet_map(races)
    s3 = L3State(horses)
    newk = [k for k, _ in NEW]
    out = []
    i = 0
    while i < len(races):
        d = races[i][0]["date"]
        j = i
        while j < len(races) and races[j][0]["date"] == d:
            j += 1
        day = races[i:j]
        if s3.last_date is not None and s3.last_date >= d:
            raise ValueError("漏れ")
        if d >= since:
            for race, rows in day:
                rs = clean_rows(rows)
                if not rs:
                    continue
                wet = mw.get((d, race["venue"], race["surface"]), False)
                X0 = state.feature(race, rs, wet)
                n = len(rs)
                X = []
                for r, x0 in zip(rs, X0):
                    hf = horse_feats(horses.get(r["horse"]), race, r, s3.l3)
                    for name, key in s3.keys(race, r).items():
                        hf[name] = lae(*s3.ae[key]) if key else 0.0
                    hf["field_size"] = n
                    hf["frame_pct"] = (r["no"] - 1) / max(1, n - 1) if r.get("no") else 0.5
                    hf["class_level"] = KL.get(race.get("klass"), 2)
                    hf["dist_k"] = race["dist"] / 1000.0
                    hf["is_turf"] = 1.0 if race["surface"] == "芝" else 0.0
                    mo = int(d[5:7])
                    hf["month_sin"] = math.sin(2 * math.pi * mo / 12); hf["month_cos"] = math.cos(2 * math.pi * mo / 12)
                    hf["morning_wet_f"] = 1.0 if wet else 0.0
                    X.append(list(x0) + [float(hf.get(k, 0.0)) for k in newk])
                p = market_probs(rs)
                out.append((d, race["code"], X, [math.log(x) for x in p], [r["finish"] for r in rs].index(1), race, rs))
        state.update(d, day)
        s3.update(d, day)
        i = j
    return out
