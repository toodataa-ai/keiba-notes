"""条件の当てはめ（金曜の一覧用）。答えは3つ：
  "yes" ＝金曜に分かる情報だけで当てはまる
  "day" ＝金曜に分かる部分は当てはまり、当日の情報（馬体重・確定人気・確定オッズ）待ち
  None  ＝当てはまらない
前日オッズがあれば、"day" の馬に prov（前日オッズで仮判定：True/False）を付ける。
ChatGPT の条件の言葉の決まりは build_conditions.GPT_RULES（台帳どおり）。
"""
from __future__ import annotations

U = "unknown"     # 当日まで分からない


def tri(*xs):
    """部品の答え（True/False/U）をまとめる"""
    if any(x is False for x in xs):
        return False
    if all(x is True for x in xs):
        return True
    return U


def _pop(f, lo, hi, use_prov):
    p = f.get("pop") if not use_prov else f.get("pre_pop")
    if p is None:
        return U
    return lo <= p <= hi


def _odds(f, lo, hi, use_prov):
    o = f.get("odds") if not use_prov else f.get("pre_odds")
    if o is None:
        return U
    return lo <= o < hi


def _weight(f, test):
    w = f.get("weight")
    return U if w is None else test(w)


def gpt_atoms(f: dict, use_prov: bool = False) -> dict:
    """ChatGPT の条件ごとの答え（True/False/U）。f は1頭の材料（friday.horse_facts）"""
    pv = f.get("prev") or {}
    has_prev = bool(pv.get("date"))
    s2d = bool(has_prev and pv.get("surface") == "芝" and f["surface"] == "ダート")
    pdist = pv.get("dist")
    short100 = bool(pdist and pdist - f["dist"] > 100)
    gap = f.get("gap")
    line = f.get("sire_line")
    pop13 = _pop(f, 1, 3, use_prov)
    pop10 = _pop(f, 10, 99, use_prov)
    kin = None if (f.get("carried") is None or pv.get("carried") is None) else abs(f["carried"] - pv["carried"]) < 1
    nori = None if (not f.get("jockey_id") or not pv.get("jockey_id")) else str(f["jockey_id"]) != str(pv["jockey_id"])
    out = {
        "B01": tri(bool(pdist), _weight(f, lambda w: w >= 521), (line == "ダンチヒ系") or short100, _odds(f, 50, 100, use_prov)),
        "B02": tri(s2d, pop13, line == "サドラーズウェルズ系"),
        "E01": tri(s2d, bool(f.get("dirt_exp")), not f.get("dirt_top3"), _pop(f, 2, 3, use_prov), f.get("e01_pop1_ok", U) if not use_prov else f.get("e01_pop1_ok_pre", U)),
        "F55": tri(s2d, pop13),
        "F56": tri(s2d, 1401 <= f["dist"] <= 1800, pop13),
        "F57": tri(kin is True, s2d, pop13),
        "F58": tri(bool(pdist) and abs(pdist - f["dist"]) <= 100, s2d, pop13),
        "F59": tri(s2d, f.get("gpt_age") == 3, pop13),
        "F63": tri(_weight(f, lambda w: w <= 439), s2d),
        "F72": tri(gap is not None and gap >= 181, nori is True, pop10),
        "F73": tri(f.get("sire") == "ロードカナロア", short100, pop13),
        "F74": tri(gap is not None and gap >= 181, pop13),
        "F75": tri(f.get("gpt_age") == 2, gap is not None and gap <= 10, pop10),
    }
    return out


def e01_field(facts: list[dict], use_prov: bool) -> None:
    """E01 の「1番人気は非該当」（レース単位）。1番人気の馬が E01 の馬の条件（芝→ダ・ダート経験あり・3着内なし）に当たらなければ True"""
    key = "pre_pop" if use_prov else "pop"
    pops = [x for x in facts if x.get(key) == 1]
    if not pops:
        val = U
    else:
        x = pops[0]; pv = x.get("prev") or {}
        hit = bool(pv.get("date") and pv.get("surface") == "芝" and x["surface"] == "ダート" and x.get("dirt_exp") and not x.get("dirt_top3"))
        val = not hit
    for x in facts:
        x["e01_pop1_ok_pre" if use_prov else "e01_pop1_ok"] = val


def verdict(now, prov=None) -> dict | None:
    """now：金曜の答え（True/False/U）、prov：前日オッズで仮判定した答え"""
    if now is False:
        return None
    if now is True:
        return {"v": "yes"}
    return {"v": "day", "prov": None if prov is None or prov == U else bool(prov)}
