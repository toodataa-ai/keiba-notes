"""オッズ土台の補正モデル（研究のみ・予想には使わない）：特徴づくり。

決まり（漏れ防止）：
- 特徴は「そのレースの日より前」に確定した記録だけで作る。同じ日の他のレースの結果も使わない
  （正式予想は朝に固定するため）。記録の更新は、その日の全レースの特徴を作り終えてから行う。
- 例外は「朝の馬場」だけ：その日・その競馬場・その芝ダの最初のレースの馬場状態を、
  朝の公式発表の代わりに使う（過去の朝の発表は保存されていないため。以前の馬場の研究と同じ代用）。
- 当日の馬体重（発走約1時間前の発表）は朝に分からないので使わない。体重は前走の値を使う。
- 補正上がり指数（ACI）の位置取り補正表は closing_index_v1/production_profile_v1_1.json
  （外部データの2015〜2018年で固定済み）をそのまま使い、ここでは作り直さない。

入力は trends_v1.parse.parse_race の (race, rows) と、馬の血統（非公開 data_v2 の horses_*.jsonl）。
"""
from __future__ import annotations

import collections
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / "closing_index_v1" / "production_profile_v1_1.json"

# 候補の特徴（順番は固定。名前は結果の表に出る）
NAMES = [
    "aci_last",        # 前走の補正上がり指数（ACI の z。位置取り補正後、同じレースの中での上がりの速さ）
    "aci_mean3",       # 直近3走の ACI の z の平均（走数が少ないほど0へ縮める）
    "going_fit",       # 朝の馬場が道悪のとき：その馬の道悪での着順のよさ − 普段（良のときは0）
    "jockey_ae",       # 騎手の A/E（オッズ由来の期待に対する実際の勝ち。対数・縮小つき）
    "sire_ae",         # 父×芝ダの A/E（同上）
    "trainer_ae",      # 調教師の A/E（同上。factor_screen で前半→後半に続いた調教師がいたため候補に）
    "prev_6_9",        # 前走6〜9着（factor_screen：前半・後半とも A/E>1）
    "dist_short",      # 前走から距離短縮（同上）
    "prev_below_pop",  # 前走が人気より凡走（着順 > 人気+1）（同上）
    "heavy_prev",      # 前走の馬体重 521kg 以上（同上。当日体重は朝に未確定のため前走）
    "light_prev",      # 前走の馬体重 440kg 以下（factor_screen：前半・後半とも A/E<1＝買われすぎ）
    "starts_4_9",      # 出走数 4〜9戦（factor_screen：前半・後半とも A/E>1）
    "seattle_line",    # 父の系統がシアトルスルー系（factor_screen：前半・後半とも A/E>1）
]
LABELS = {
    "aci_last": "前走の補正上がり指数（ACI）", "aci_mean3": "直近3走のACIの平均", "going_fit": "道悪の得意不得意（朝の馬場が道悪のときだけ）",
    "jockey_ae": "騎手のA/E", "sire_ae": "父×芝ダのA/E", "trainer_ae": "調教師のA/E", "prev_6_9": "前走6〜9着",
    "dist_short": "距離短縮", "prev_below_pop": "前走が人気より凡走", "heavy_prev": "前走の馬体重521kg以上",
    "light_prev": "前走の馬体重440kg以下", "starts_4_9": "出走数4〜9戦", "seattle_line": "父の系統シアトルスルー系",
}
# 追加検証 v2（README の事前登録どおり。X の末尾に足す。v1 の列の番号は変えない）
NAMES_V2 = [
    "race_level",      # A：前走で一緒に走った他の馬のうち、その後（今回の前日まで）に勝った馬の割合
    "bias_against",    # B：前走の日の馬場傾向（前残り・外有利）に逆らう位置にいたか
]
LABELS.update({"race_level": "A：前走のレースレベル（相手のその後の勝ち上がり率）", "bias_against": "B：前走の馬場傾向への逆らい"})
ALL_NAMES = NAMES + NAMES_V2
K_AE = 10.0     # A/E の縮小（期待の勝ち数の目安）


def lae(w: float, e: float, k: float = K_AE) -> float:
    return math.log((w + k) / (e + k))


def _band(d: int) -> str:
    return "sprint_1400" if d <= 1400 else "mile_1800" if d <= 1800 else "middle_2200" if d <= 2200 else "staying_2400plus"


def _pos_band(pct: float) -> str:
    return "front" if pct <= 0.20 else "stalk" if pct <= 0.40 else "mid" if pct <= 0.65 else "rear"


class AciProfile:
    """ACI の位置取り補正（固定の表を読むだけ）"""

    def __init__(self, path: Path = PROFILE):
        pa = json.loads(Path(path).read_text(encoding="utf-8"))["position_adjustment"]
        self.exact = {(r["surface"], r["distance_band"], r["position_band"]): r["expected_raw_close_z"] for r in pa["exact"]}
        self.surf = {(r["surface"], r["position_band"]): r["expected_raw_close_z"] for r in pa["surface_position_fallback"]}
        self.pos = {r["position_band"]: r["expected_raw_close_z"] for r in pa["position_only_fallback"]}
        self.g = pa["global_mean"]

    def expected(self, surf: str, dband: str, pband: str) -> float:
        return self.exact.get((surf, dband, pband), self.surf.get((surf, pband), self.pos.get(pband, self.g)))


def race_aci(race: dict, rows: list, prof: AciProfile) -> dict:
    """1レースの結果から、馬ごとの位置取り補正後の上がり z（adjusted_close_z）。結果が出た後にだけ呼ぶ。"""
    vals = [r["last3"] for r in rows if r.get("last3")]
    if len(vals) < 4:
        return {}
    s = sorted(vals); n = len(s)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    mad = sorted(abs(v - med) for v in vals)
    m2 = mad[n // 2] if n % 2 else (mad[n // 2 - 1] + mad[n // 2]) / 2
    scale = 1.4826 * m2
    if scale < 0.15:
        mu = sum(vals) / n
        sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / (n - 1)) if n > 1 else 0.2
        scale = max(sd, 0.15)
    surf = "turf" if race["surface"] == "芝" else "dirt"
    out = {}
    for r in rows:
        if not r.get("last3") or not r.get("pass") or not r.get("horse"):
            continue
        pct = min(1.0, max(0.0, (r["pass"][-1] - 1) / max(1, len(rows) - 1)))
        z = (med - r["last3"]) / scale - prof.expected(surf, _band(race["dist"]), _pos_band(pct))
        out[r["horse"]] = max(-3.0, min(3.0, z))
    return out


def market_probs(rows: list):
    """単勝オッズから勝つ確率（1/オッズを合計1に直す＝控除の補正）。"""
    inv = [1.0 / r["odds"] for r in rows]
    t = sum(inv)
    return [x / t for x in inv]


def clean_rows(rows: list):
    """取消・除外（オッズなし）を除き、勝ち馬がちょうど1頭のレースだけ使う。使えなければ None"""
    rs = [r for r in rows if r.get("odds") and r.get("horse")]
    if len(rs) < 3 or len(rs) < 0.8 * len(rows):
        return None
    if sum(1 for r in rs if r.get("finish") == 1) != 1:
        return None
    return rs


class State:
    """前日までの記録。feature() は読むだけ、update() はその日の全レースの後に呼ぶ。"""

    def __init__(self, sire_of: dict | None = None, line_of: dict | None = None, prof: AciProfile | None = None,
                 ef: list | None = None, min_day_races: int | None = None):
        self.sire_of = sire_of or {}
        self.line_of = line_of or {}
        self.prof = prof or AciProfile()
        self.hist = collections.defaultdict(list)   # 馬 -> [{date,dist,finish,heads,pop,weight,aci,wet,pct}]
        self.ae = collections.defaultdict(lambda: [0.0, 0.0])  # (種類, キー) -> [勝ち, 期待]
        self.last_date = None
        # v2
        self.runners = {}                  # レースコード -> 着順のある馬
        self.last_win = {}                 # 馬 -> 最後に勝った日（前日まで）
        self.day_bias = {}                 # (日付, 競馬場, 芝ダ) -> (前残り, 外有利)
        self.ef = ef                       # 人気から期待される着順の表（2018年だけで固定）。None なら B は0
        from baba_bias_v1.core import MIN_DAY_RACES
        self.min_day_races = MIN_DAY_RACES if min_day_races is None else min_day_races

    # ---- 読むだけ ----
    def feature(self, race: dict, rows: list, morning_wet: bool) -> list[list[float]]:
        if self.last_date is not None and self.last_date >= race["date"]:
            raise ValueError("記録がレースの日以降まで進んでいる（漏れ）: %s >= %s" % (self.last_date, race["date"]))
        surf = race["surface"]
        X = []
        for r in rows:
            h = self.hist.get(r["horse"], [])
            prev = h[-1] if h else None
            acis = [x["aci"] for x in h if x["aci"] is not None]
            aci_last = acis[-1] if acis else 0.0
            a3 = acis[-3:]
            aci_mean3 = sum(a3) / (len(a3) + 1.0) if a3 else 0.0
            gfit = 0.0
            if morning_wet and h:
                pcts = [x["pct"] for x in h if x["pct"] is not None]
                wets = [x["pct"] for x in h if x["pct"] is not None and x["wet"]]
                if pcts and wets:
                    base = sum(pcts) / len(pcts)
                    wet = (sum(wets) + 2.0 * base) / (len(wets) + 2.0)
                    gfit = base - wet          # 正＝道悪のほうが着順がよい
            sire = self.sire_of.get(r["horse"])
            x = [
                aci_last, aci_mean3, gfit,
                lae(*self.ae[("j", r.get("jockey"))]) if r.get("jockey") else 0.0,
                lae(*self.ae[("s", sire, surf)]) if sire else 0.0,
                lae(*self.ae[("t", r.get("trainer"))]) if r.get("trainer") else 0.0,
                1.0 if prev and isinstance(prev["finish"], int) and 6 <= prev["finish"] <= 9 else 0.0,
                1.0 if prev and prev["dist"] - race["dist"] > 100 else 0.0,
                1.0 if prev and isinstance(prev["finish"], int) and prev["pop"] and prev["finish"] > prev["pop"] + 1 else 0.0,
                1.0 if prev and prev["weight"] and prev["weight"] >= 521 else 0.0,
                1.0 if prev and prev["weight"] and prev["weight"] <= 440 else 0.0,
                1.0 if 4 <= len(h) <= 9 else 0.0,
                1.0 if sire and self.line_of.get(sire) == "シアトルスルー系" else 0.0,
                self._race_level(r["horse"], prev),
                self._bias_against(prev),
            ]
            X.append(x)
        return X

    def _race_level(self, hid, prev) -> float:
        if not prev or not prev.get("code"):
            return 0.0
        others = [h for h in self.runners.get(prev["code"], []) if h != hid]
        if not others:
            return 0.0
        return sum(1 for h in others if self.last_win.get(h, "") > prev["date"]) / len(others)

    def _bias_against(self, prev) -> float:
        if not prev:
            return 0.0
        b = self.day_bias.get((prev["date"], prev.get("venue"), prev.get("surface")))
        if not b:
            return 0.0
        v = 0.0
        if prev.get("pos_pct") is not None:
            v += b[0] * (prev["pos_pct"] - 0.5)
        if prev.get("no_pct") is not None:
            v += b[1] * (0.5 - prev["no_pct"])
        return v

    def _day_bias(self, date, day_races):
        """その日の競馬場・芝ダごとの前残り・外有利（baba_bias_v1 と同じ計算。結果が出た後にだけ呼ぶ）"""
        if self.ef is None:
            return
        from baba_bias_v1.core import race_front_outer
        acc = collections.defaultdict(list)
        for race, rows in day_races:
            if race["surface"] not in ("芝", "ダート"):
                continue
            hs = [{"fin": r["finish"], "pop": r.get("pop"), "pos": r.get("pass"), "no": r.get("no")}
                  for r in rows if isinstance(r.get("finish"), int) and r.get("no")]
            fo = race_front_outer({"n": len(hs), "horses": hs}, self.ef)
            if fo:
                acc[(race["venue"], race["surface"])].append(fo)
        for (v, sf), xs in acc.items():
            if len(xs) >= self.min_day_races:
                self.day_bias[(date, v, sf)] = (sum(x["front"] for x in xs) / len(xs), sum(x["outer"] for x in xs) / len(xs))

    # ---- その日が終わってから ----
    def update(self, date: str, day_races: list):
        """day_races: その日の [(race, rows)]（rows は clean 前の全頭でよい）"""
        for race, rows in day_races:
            aci = race_aci(race, rows, self.prof)
            rs = clean_rows(rows)
            ps = dict(zip([r["horse"] for r in rs], market_probs(rs))) if rs else {}
            wet = race.get("going") not in (None, "良")
            n = len(rows)
            self.runners[race["code"]] = [r["horse"] for r in rows if r.get("horse") and isinstance(r.get("finish"), int)]
            for r in rows:
                hid = r.get("horse")
                if not hid:
                    continue
                f = r.get("finish")
                self.hist[hid].append({"date": date, "dist": race["dist"], "finish": f, "heads": n, "pop": r.get("pop"),
                                       "weight": r.get("weight"), "aci": aci.get(hid), "wet": wet,
                                       "pct": (f - 1) / max(1, n - 1) if isinstance(f, int) else None,
                                       "code": race["code"], "venue": race.get("venue"), "surface": race["surface"],
                                       "pos_pct": (r["pass"][-1] - 1) / max(1, n - 1) if r.get("pass") else None,
                                       "no_pct": (r["no"] - 1) / max(1, n - 1) if r.get("no") else None})
                if f == 1:
                    self.last_win[hid] = date
                if hid in ps:
                    w = 1.0 if f == 1 else 0.0; p = ps[hid]
                    sire = self.sire_of.get(hid)
                    for key in (("j", r.get("jockey")), ("t", r.get("trainer")), ("s", sire, race["surface"]) if sire else None):
                        if key and key[1]:
                            self.ae[key][0] += w; self.ae[key][1] += p
        self._day_bias(date, day_races)
        self.last_date = date


def morning_wet_map(races: list) -> dict:
    """(日付, 競馬場, 芝ダ) -> その日の最初のレースの馬場が道悪か（朝の公式発表の代用）"""
    first = {}
    for race, _ in races:
        k = (race["date"], race["venue"], race["surface"])
        if k not in first or race["no"] < first[k][0]:
            first[k] = (race["no"], race.get("going"))
    return {k: (g not in (None, "良")) for k, (_, g) in first.items()}


def build_rows(races: list, state: State, since: str = "2019-01-01", keep=None, alt_odds=None, alt_out=None):
    """races: [(race, rows)]（日付順でなくてよい）。返り値：[(日付, コード, X, log市場確率, 勝ち馬index, race, rows)]。
    keep(race) が真のレースだけ行を作る（記録の更新は全レースで行う）。
    alt_odds={コード: {馬番: オッズ}} を渡すと、そのレースは確定オッズの代わりにこのオッズでも行を作り alt_out に足す
    （発走前に保存したオッズでの比較用。確定オッズが読めないレースでも作れる）。"""
    races = [(a, b) for a, b in races if a["surface"] in ("芝", "ダート")]
    races.sort(key=lambda t: (t[0]["date"], t[0]["code"]))
    mw = morning_wet_map(races)
    out = []
    i = 0
    while i < len(races):
        d = races[i][0]["date"]
        j = i
        while j < len(races) and races[j][0]["date"] == d:
            j += 1
        day = races[i:j]
        if d >= since:
            for race, rows in day:
                if keep is not None and not keep(race):
                    continue
                if alt_odds and race["code"] in alt_odds and alt_out is not None:
                    od = alt_odds[race["code"]]
                    ra = clean_rows([dict(r, odds=od.get(r.get("no"))) for r in rows])
                    if ra:
                        X = state.feature(race, ra, mw.get((d, race["venue"], race["surface"]), False))
                        alt_out.append((d, race["code"], X, [math.log(x) for x in market_probs(ra)], [r["finish"] for r in ra].index(1), race, ra))
                rs = clean_rows(rows)
                if not rs:
                    continue
                X = state.feature(race, rs, mw.get((d, race["venue"], race["surface"]), False))
                p = market_probs(rs)
                w = [r["finish"] for r in rs].index(1)
                out.append((d, race["code"], X, [math.log(x) for x in p], w, race, rs))
        state.update(d, day)
        i = j
    return out


def load_pedigree(data_dir: Path):
    """馬ID -> 父、父 -> 系統。血統以外の項目は読まない。"""
    import glob
    import sys
    sys.path.insert(0, str(ROOT))
    from sire_db_v1.lineage import lineage_map
    hs = {}
    for f in sorted(glob.glob(str(Path(data_dir) / "horses_*.jsonl"))):
        for line in open(f, encoding="utf-8"):
            h = json.loads(line)
            if (h.get("ped") or {}).get("sire"):
                hs[h["id"]] = {"id": h["id"], "ped": h["ped"]}
    LM, _ = lineage_map(hs)
    return {k: v["ped"]["sire"] for k, v in hs.items()}, LM
