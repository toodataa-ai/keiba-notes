"""予想家の理論の検証（研究のみ）：理論ごとの「評価する印（+）」「消す印（−）」と連続の材料を作る。

漏れ防止：材料はそのレースの日より前の記録だけ（馬の履歴・過去レースの結果ページ・過去の統計）。
今回のレースから使うのは、出馬表で朝に分かる項目（馬番・枠・頭数・距離・芝ダ・競馬場・朝の馬場の代用）だけ。
朝の馬場の代用は v1 と同じ（その日・その場・その芝ダの最初のレースの馬場）。
"""
from __future__ import annotations

import bisect
import collections
import json
import math
import re
from datetime import date as _date
from pathlib import Path

from baba_bias_v1.core import race_front_outer
from market_residual_v1.bigdata import JRA, _band, _f, _margin, _pass
from market_residual_v1.features import clean_rows, lae, market_probs, morning_wet_map

THEORIES = {
    "T0": "ユーザー：ハンデ戦の斤量減",
    "T1": "双馬毅：前走不利・今回条件好転",
    "T2": "メシ馬：走行距離ロス（代用）",
    "T3": "みねた：展開・隊列",
    "T4": "今井雅宏：Mの法則（反動・消耗・休養・距離）",
    "T5": "マジマジ：レース映像による不利の分類",
    "T6": "夏目耕四郎：ギャップレート（ラップ適性）",
    "T7": "亀谷敬正：血統ビーム（血統×条件）",
    "T8": "井内利彰：コース別調教適性",
    "T9": "西田和彦：スピード指数",
    "T10": "学術：本命・大穴バイアス",
}
# (名前, 理論, 向き +評価/−消し, 説明)
FLAGS = [
    ("t0_handicap_drop", "T0", "+", "ハンデ戦で、斤量が前3走の平均より2kg以上軽い"),
    ("t1_against_bias", "T1", "+", "前走の日の馬場傾向（前残り・外有利）に逆らう位置にいた（上位1割）"),
    ("t1_cond_back", "T1", "+", "前走は苦手な条件（芝ダ・距離帯・良/道悪のどれか）で、今回はその馬の得意な条件"),
    ("t2_outside_loss", "T2", "+", "前走で2つ以上のコーナーで外を併走し、4〜9着"),
    ("t3_lone_leader", "T3", "+", "出走馬の中で、近走で先行していた馬がこの馬だけ"),
    ("t3_contested_front", "T3", "−", "先行馬で、ほかに先行馬が3頭以上いる"),
    ("t3_closer_fast_pace", "T3", "+", "差し・追込で、先行馬が4頭以上いる"),
    ("t4_rebound", "T4", "−", "前走で人気より大きく好走して3着内、間隔4週以内（激走の反動）"),
    ("t4_heavy_schedule", "T4", "−", "直近9週で3走以上（連戦の消耗）"),
    ("t4_fresh", "T4", "+", "休養明け（前走から13週以上）"),
    ("t4_shorten", "T4", "+", "距離短縮200m以上"),
    ("t6_lap_match", "T6", "+", "今回のコースの典型的なラップの型が、その馬の得意な型（上位2割）"),
    ("t6_lap_mismatch", "T6", "−", "今回のコースのラップの型が、その馬の苦手な型（下位2割）"),
    ("t7_sire_cond_good", "T7", "+", "父×芝ダ×良/道悪×距離帯の成績が良い（上位2割、オッズ比）"),
    ("t7_sire_cond_bad", "T7", "−", "父×芝ダ×良/道悪×距離帯の成績が悪い（下位2割）"),
    ("t9_speed_top_unpop", "T9", "+", "近3走の最高スピード指数が出走馬で1位なのに、前走4番人気以下"),
    ("t9_speed_low", "T9", "−", "近3走の最高スピード指数が出走馬の下位3分の1"),
]
CONT = [  # 連続の材料（オッズ＋理論の改善量を測るため）
    ("c0_handicap_drop", "T0"), ("c1_against_bias", "T1"), ("c1_cond_back", "T1"), ("c2_outside", "T2"), ("c3_pace_fit", "T3"),
    ("c4_rebound", "T4"), ("c4_runs9w", "T4"), ("c4_days", "T4"), ("c6_lap_fit", "T6"),
    ("c7_sire_cond", "T7"), ("c9_speed_rel", "T9"),
]
FLAG_NAMES = [f[0] for f in FLAGS]
CONT_NAMES = [c[0] for c in CONT]


def laps(tables):
    """['12.0(12.0)', '22.8(10.8)', ...] の表 → 200mごとのラップ（秒）"""
    out = []
    for tb in tables or []:
        if tb and tb[0] and re.match(r"\d+m$", tb[0][0] or ""):
            for i in range(1, len(tb), 2):
                for cell in tb[i]:
                    m = re.search(r"\((\d+\.\d)\)", cell or "")
                    if m:
                        out.append(float(m.group(1)))
    return out


def accel(lp):
    """上がりの加速（中盤の平均ラップ − 最後の3つの平均）。正＝瞬発力勝負、負＝消耗戦"""
    if len(lp) < 6:
        return None
    mid = lp[1:-3]
    return sum(mid) / len(mid) - sum(lp[-3:]) / 3


def corner_outside(tables):
    """コーナー通過順の表 → {馬番: 外を併走したコーナーの数}。（ ）は併走で、内側から書く決まりと仮定（代用）"""
    cnt = collections.Counter()
    for tb in tables or []:
        if tb and tb[0][:2] == ["コーナー", "通過順位"]:
            for row in tb[1:]:
                for g in re.findall(r"\(([^)]*)\)", row[1] if len(row) > 1 else ""):
                    nos = [int(x) for x in re.findall(r"\d+", g)]
                    for n in nos[1:]:
                        cnt[n] += 1
    return cnt


def race_info(rec, race, rows):
    """過去レースとして参照する情報（結果が出た後の情報。そのレースより後の日の材料にだけ使う）"""
    pg = rec["pages"]["result"]
    tables = pg.get("tables") or []
    m = re.search(r"馬場： \S+ (.+?) 本賞金", pg.get("text") or "")
    return {"date": race["date"], "venue": race["venue"], "surface": race["surface"], "dist": race["dist"],
            "going": race.get("going"), "n": len(rows), "accel": accel(laps(tables)), "outside": corner_outside(tables),
            "handicap": bool(m and "ハンデ" in m.group(1))}


class TheoryState:
    """前日までの統計（記録はその日の全レースの材料を作り終えてから進める）"""

    def __init__(self, horses, ef):
        self.h = horses
        self.ef = ef
        self.info = {}                                   # 過去レースのコード -> race_info
        self.day_bias = {}                               # (日付, 場, 芝ダ) -> (前残り, 外有利)
        self.course_acc = collections.defaultdict(list)  # (場, 芝ダ, 距離) -> 過去の加速
        self.std = collections.defaultdict(list)         # (場, 芝ダ, 距離, 道悪か) -> 過去の勝ち時計
        self.ae = collections.defaultdict(lambda: [0.0, 0.0])
        self.last = None

    def sire(self, hid):
        return (self.h.get(hid) or {}).get("sire")

    def update(self, d, day):
        """day：その日の [(rec, race, rows)]"""
        acc = collections.defaultdict(list)
        for rec, race, rows in day:
            self.info[race["code"]] = race_info(rec, race, rows)
            if race["surface"] not in ("芝", "ダート"):
                continue
            hs = [{"fin": r["finish"], "pop": r.get("pop"), "pos": r.get("pass"), "no": r.get("no")}
                  for r in rows if isinstance(r.get("finish"), int) and r.get("no")]
            fo = race_front_outer({"n": len(hs), "horses": hs}, self.ef)
            if fo:
                acc[(race["venue"], race["surface"])].append(fo)
            a = self.info[race["code"]]["accel"]
            if a is not None:
                self.course_acc[(race["venue"], race["surface"], race["dist"])].append(a)
            w = [r for r in rows if r.get("finish") == 1 and r.get("time")]
            wet = race.get("going") not in (None, "良")
            if w:
                self.std[(race["venue"], race["surface"], race["dist"], wet)].append(w[0]["time"])
            rs = clean_rows(rows)
            if rs:
                for r, p in zip(rs, market_probs(rs)):
                    s = self.sire(r["horse"])
                    if s:
                        k = ("sc", s, race["surface"], wet, _band(race["dist"]))
                        self.ae[k][0] += 1.0 if r["finish"] == 1 else 0.0
                        self.ae[k][1] += p
        for (v, sf), xs in acc.items():
            if len(xs) >= 4:
                self.day_bias[(d, v, sf)] = (sum(x["front"] for x in xs) / len(xs), sum(x["outer"] for x in xs) / len(xs))
        self.last = d

    # ---- 1頭の材料（読むだけ） ----
    def speed(self, run):
        """過去の1走のスピード指数（同じ場・芝ダ・距離・良/道悪の勝ち時計の平均より何％速いか。基準はその走より前の記録だけ）"""
        inf = self.info.get(run.get("code"))
        t = _time(run.get("time"))
        if not inf or not t:
            return None
        ws = self.std.get((inf["venue"], inf["surface"], inf["dist"], inf["going"] not in (None, "良")))
        if not ws or len(ws) < 5:
            return None
        base = sum(ws) / len(ws)    # 注：この基準には、その走より後の勝ち時計も入りうる → 使うのは「今回の日より前」の記録だけなので漏れではない
        return (base - t) / base * 100


def _time(s):
    m = re.match(r"(\d+):(\d+\.\d)", str(s or ""))
    return int(m.group(1)) * 60 + float(m.group(2)) if m else None


def _fp(x):
    return (x["finish"] - 1) / max(1, (x.get("heads") or 2) - 1) if isinstance(x.get("finish"), int) and x.get("heads") else None


def _early(x):
    ps = _pass(x.get("passing"))
    return (ps[0] - 1) / max(1, (x.get("heads") or 2) - 1) if ps and x.get("heads") else None


def horse_part(st: TheoryState, hid, race, wet_now):
    """馬ごと（ほかの馬に関係しない部分）"""
    hm = st.h.get(hid)
    d = race["date"]
    o = {}
    if not hm:
        return o, None
    k = bisect.bisect_left(hm["dates"], d)
    past = [x for x in hm["runs"][:k] if x.get("venue") in JRA and x.get("surface") in ("芝", "ダート")]
    if not past:
        return o, None
    p = past[-1]
    pinf = st.info.get(p.get("code"))
    # T0：ハンデ戦の斤量減（今回の斤量は出馬表で朝に分かる）
    cur = next((x for x in hm["runs"][k:] if x.get("code") == race["code"]), None)
    pc = [_f(x.get("carried")) for x in past[-3:] if _f(x.get("carried"))]
    if race.get("handicap") and cur and _f(cur.get("carried")) and len(pc) == 3:
        o["c0_handicap_drop"] = sum(pc) / 3 - _f(cur["carried"])
    gap = (_date.fromisoformat(d) - _date.fromisoformat(p["date"])).days
    # T1：前走の馬場傾向への逆らい
    if pinf:
        b = st.day_bias.get((p["date"], pinf["venue"], pinf["surface"]))
        if b:
            v = 0.0
            ps = _pass(p.get("passing"))
            if ps and p.get("heads"):
                v += b[0] * ((ps[-1] - 1) / max(1, p["heads"] - 1) - 0.5)
            if p.get("horse_no") and p.get("heads"):
                v += b[1] * (0.5 - (int(p["horse_no"]) - 1) / max(1, p["heads"] - 1))
            o["c1_against_bias"] = v
    # T1：苦手条件→得意条件
    def cond(x, inf):
        return (x.get("surface"), _band(x["dist"]) if x.get("dist") else None, (inf or {}).get("going") not in (None, "良") if inf else None)
    fps = [(cond(x, st.info.get(x.get("code"))), _fp(x)) for x in past if _fp(x) is not None]
    if len(fps) >= 3 and pinf:
        mu = sum(f for _, f in fps) / len(fps)
        def cond_score(c):   # その条件のどれか1つでも当てはまる走の平均との差（正＝得意）
            xs = [f for cc, f in fps if any(a is not None and a == b for a, b in zip(cc, c))]
            return mu - (sum(xs) + 2 * mu) / (len(xs) + 2) if xs else 0.0
        prev_c = cond(p, pinf)
        now_c = (race["surface"], _band(race["dist"]), wet_now)
        o["c1_cond_back"] = cond_score(now_c) - cond_score(prev_c) if prev_c != now_c else 0.0
    # T2：前走の外の併走
    if pinf and p.get("horse_no"):
        o["c2_outside"] = float(pinf["outside"].get(int(p["horse_no"]), 0))
        o["_prev_fin"] = p.get("finish")
    # T4
    vs = None
    if _fp(p) is not None and isinstance(p.get("ninki"), int) and p.get("heads"):
        vs = (p["ninki"] - 1) / max(1, p["heads"] - 1) - _fp(p)
    o["c4_rebound"] = (vs if vs and vs > 0 and isinstance(p.get("finish"), int) and p["finish"] <= 3 else 0.0) * (1.0 if gap <= 28 else 0.0)
    o["c4_runs9w"] = float(sum(1 for x in past if (_date.fromisoformat(d) - _date.fromisoformat(x["date"])).days <= 63))
    o["c4_days"] = math.log1p(gap)
    o["_gap"] = gap
    o["_dist_change"] = race["dist"] - p["dist"] if p.get("dist") else 0
    # T6：ラップの型の得意不得意（加速が大きいレースと小さいレースでの着順の差）
    pr = [(st.info[x["code"]]["accel"], _fp(x)) for x in past if x.get("code") in st.info and st.info[x["code"]]["accel"] is not None and _fp(x) is not None]
    hist_acc = st.course_acc.get((race["venue"], race["surface"], race["dist"]))
    if len(pr) >= 4 and hist_acc and len(hist_acc) >= 10:
        med = sorted(a for a, _ in pr)[len(pr) // 2]
        hi = [f for a, f in pr if a > med]; lo = [f for a, f in pr if a <= med]
        if hi and lo:
            apt = sum(lo) / len(lo) - sum(hi) / len(hi)          # 正＝瞬発力勝負（加速が大きい）のほうが着順がよい
            exp_acc = sum(hist_acc) / len(hist_acc)
            o["c6_lap_fit"] = apt * (exp_acc - med)               # コースの典型の加速が、その馬の中央値より大きいほど瞬発型が有利
    # T7
    s = st.sire(hid)
    if s:
        o["c7_sire_cond"] = lae(*st.ae[("sc", s, race["surface"], wet_now, _band(race["dist"]))], k=5.0)
    # T9
    sp = [v for v in (st.speed(x) for x in past[-3:]) if v is not None]
    if sp:
        o["_speed"] = max(sp)
    o["_early"] = [v for v in (_early(x) for x in past[-3:]) if v is not None]
    o["_prev_pop"] = p.get("ninki")
    return o, p


def race_features(st: TheoryState, race, rows, wet_now):
    """1レースの全出走馬 → (連続の材料 X, 印 F, 理論ごとの点 S)。rows は朝に分かる項目だけ使う。"""
    parts = [horse_part(st, r["horse"], race, wet_now)[0] for r in rows]
    early = [sum(o["_early"]) / len(o["_early"]) if o.get("_early") else None for o in parts]
    leaders = [e is not None and e <= 0.2 for e in early]
    nlead = sum(leaders)
    speeds = [o.get("_speed") for o in parts]
    sv = sorted([v for v in speeds if v is not None], reverse=True)
    X, F = [], []
    for o, e, ld, spd in zip(parts, early, leaders, speeds):
        # T3：展開（先行馬が少ない→先行有利、多い→差し有利）
        pace_fit = 0.0
        if e is not None:
            pace_fit = (0.5 - e) * (2.0 - nlead)            # 正＝その展開で有利な位置
        o["c3_pace_fit"] = pace_fit
        o["c9_speed_rel"] = (spd - sv[0]) if spd is not None and sv else 0.0
        X.append([float(o.get(k, 0.0)) for k in CONT_NAMES])
        f = {
            "t0_handicap_drop": o.get("c0_handicap_drop", 0.0) >= 2.0,
            "t1_against_bias": o.get("c1_against_bias", 0.0) >= 0.025,
            "t1_cond_back": o.get("c1_cond_back", 0.0) >= 0.10,
            "t2_outside_loss": o.get("c2_outside", 0) >= 2 and isinstance(o.get("_prev_fin"), int) and 4 <= o["_prev_fin"] <= 9,
            "t3_lone_leader": ld and nlead == 1,
            "t3_contested_front": ld and nlead >= 4,
            "t3_closer_fast_pace": e is not None and e >= 0.6 and nlead >= 4,
            "t4_rebound": o.get("c4_rebound", 0.0) >= 0.3,
            "t4_heavy_schedule": o.get("c4_runs9w", 0) >= 3,
            "t4_fresh": o.get("_gap", 0) >= 91,
            "t4_shorten": o.get("_dist_change", 0) <= -200,
            "t6_lap_match": o.get("c6_lap_fit", 0.0) >= 0.02,
            "t6_lap_mismatch": o.get("c6_lap_fit", 0.0) <= -0.02,
            "t7_sire_cond_good": o.get("c7_sire_cond", 0.0) >= 0.15,
            "t7_sire_cond_bad": o.get("c7_sire_cond", 0.0) <= -0.15,
            "t9_speed_top_unpop": spd is not None and sv and spd == sv[0] and isinstance(o.get("_prev_pop"), int) and o["_prev_pop"] >= 4,
            "t9_speed_low": spd is not None and len(sv) >= 6 and spd <= sv[int(len(sv) * 2 / 3)],
        }
        F.append([1.0 if f[k] else 0.0 for k in FLAG_NAMES])
    return X, F


def build(recs_races, horses, ef, since="2019-01-01"):
    """recs_races：[(rec, race, rows)]。返り値：[(日付, コード, R, X, F, log市場確率, 勝ち馬idx, 確定オッズ, handicap)]"""
    items = [t for t in recs_races if t[1]["surface"] in ("芝", "ダート")]
    items.sort(key=lambda t: (t[1]["date"], t[1]["code"]))
    mw = morning_wet_map([(b, c) for _, b, c in items])
    st = TheoryState(horses, ef)
    out = []
    i = 0
    while i < len(items):
        d = items[i][1]["date"]
        j = i
        while j < len(items) and items[j][1]["date"] == d:
            j += 1
        day = items[i:j]
        if st.last is not None and st.last >= d:
            raise ValueError("漏れ")
        if d >= since:
            for rec, race, rows in day:
                rs = clean_rows(rows)
                if not rs:
                    continue
                race = dict(race, handicap=race_info(rec, race, rs)["handicap"])
                X, F = race_features(st, race, rs, mw.get((d, race["venue"], race["surface"]), False))
                p = market_probs(rs)
                out.append((d, race["code"], race["no"], X, F, [math.log(x) for x in p], [r["finish"] for r in rs].index(1),
                            [r["odds"] for r in rs], race_info(rec, race, rs)["handicap"]))
        st.update(d, day)
        i = j
    return out
