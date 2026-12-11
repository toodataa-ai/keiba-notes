#!/usr/bin/env python3
"""NAR POST-RACE runner. Only official results; never edits pre-race prediction.

Run: python local_racing_shadow_v1/postrace.py --date 2026-10-08
Failures remain in diagnostics; reruns reuse validated saved results/reviews.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

ROOT = Path("local_racing_shadow_v1")
JST = dt.timezone(dt.timedelta(hours=9))
ENDPOINT = "https://www.keiba.go.jp/KeibaWeb/TodayRaceInfo/"
CODES = {v["label"]: int(v["nar_baba_code"]) for v in json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))["venues"].values() if v.get("enabled")}
HTTP = requests.Session()
HTTP.headers.update({"User-Agent": "Mozilla/5.0 (compatible; LocalShadowPostRace/0.2; +official-sources)",
                     "Accept-Language": "ja-JP,ja;q=0.9"})

# ユーザーが手で許可したレース名の食い違い（ChatGPT時代と同じ運用）。
# 公式の名前が下の文字列と完全に一致するときだけ許可する。日付・競馬場・R・距離・馬番と馬名の照合は通常どおり。
MANUAL_NAME_ALLOW = {
    "20261103-kanazawa-01": "能登復興ＪＢＣ２０２６金沢・門別開幕特別Ｃ１Ｃ２",  # 2026-11-05 ユーザー許可
    "20261104-funabashi-12": "２０２６ＪｏｃｋｅｙｓＦｅｓｔｉｖａｌ（６ｔｈ）Ｃ２選抜馬",  # 2026-11-05 ユーザー許可（レース名の食い違いは手で許可する運用）
    "20261104-funabashi-11": "第７２回 平和賞（地方交流）（全日本２歳優駿ＴＲ）オープン",  # 2026-11-05 ユーザー許可
    # 2026-11-14 ユーザー依頼（失敗した回顧の修正）。予想側の名前が途中で欠けただけで、日付・競馬場・R・距離・出走馬の照合は従来どおり必須
    "20261112-sonoda-05": "ＨＵＫ企画☆軽量ハンデスプリント１ｓｔＣ３ ３歳以上",
    "20261113-sonoda-05": "ＨＵＫ企画☆軽量ハンデスプリント２ｎｄＣ３ ３歳以上",
    "20261113-nagoya-04": "ゴールデンデビュー名古屋（２歳新馬）",
}


class Blocked(Exception):
    def __init__(self, state, reason):
        super().__init__(reason)
        self.state = state

def now():
    return dt.datetime.now(JST).isoformat(timespec="seconds")

def clean(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))

def timestamp(value):
    v = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if v.tzinfo is None:
        raise Blocked("BLOCKED_PROOF", f"Timezone absent: {value}")
    return v

def jread(path):
    return json.loads(path.read_text(encoding="utf-8"))

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"

def write_distinct(path, obj, mutable=False):
    content = dump(obj)
    if path.exists():
        if path.read_text(encoding="utf-8") == content:
            return False
        if not mutable:
            raise Blocked("BLOCKED_CONFLICT", f"Existing immutable artifact differs: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True

def git_proof(path, record):
    start = timestamp(record["scheduled_start_at"])
    cutoff = timestamp(record["information_cutoff_at"])
    generated = timestamp(record["generated_at"])
    if not generated <= cutoff < start:
        raise Blocked("BLOCKED_PROOF", "generated/cutoff/start invalid")
    rows = subprocess.check_output(["git", "log", "--no-renames", "--format=%H|%cI",
                                    "--", str(path)], text=True).splitlines()
    if len(rows) != 1:
        raise Blocked("BLOCKED_PROOF", f"Expected exactly one initial commit, found {len(rows)}")
    sha, committed = rows[0].split("|", 1)
    if timestamp(committed) >= start:
        raise Blocked("BLOCKED_PROOF", "Initial Git commit after scheduled start")
    mirror = Path("docs/data/local-racing-shadow") / "predictions" / record["date"] / path.name
    if not mirror.exists() or mirror.read_bytes() != path.read_bytes():
        raise Blocked("BLOCKED_PROOF", "Missing/different public prediction mirror")
    manifest = jread(Path("docs/data/local_racing_shadow_public.json"))
    matches = [r for r in manifest.get("races", []) if r.get("race_id") == record["race_id"]]
    if len(matches) != 1 or matches[0].get("proof_commit") != sha:
        raise Blocked("BLOCKED_PROOF", "Manifest proof_commit mismatch")
    if matches[0].get("prediction_path") != ("data/local-racing-shadow/predictions/" + record["date"] + "/" + path.name):
        raise Blocked("BLOCKED_PROOF", "Manifest prediction path mismatch")
    return sha

def http_html(route, params):
    url = ENDPOINT + route + "?" + urlencode(params)
    err = None
    for i in range(3):
        try:
            r = HTTP.get(url, timeout=35)
            r.raise_for_status()
            r.encoding = r.apparent_encoding or r.encoding
            if "地方競馬情報サイト" not in r.text:
                raise Blocked("BLOCKED_FETCH", "NAR identity marker absent")
            return BeautifulSoup(r.text, "html.parser"), url
        except (requests.RequestException, Blocked) as exc:
            err = exc
            if i < 2:
                time.sleep(i + 1)
    raise Blocked("BLOCKED_FETCH", f"{url}: {err}")

def validate_prediction(path, p, date, enabled):
    rid = p.get("race_id")
    if (p.get("date") != date or path.stem != rid or path.parent.name != date or
            rid != f"{date.replace('-', '')}-{next((k for k, v in enabled.items() if v == p.get('venue')), '')}-{int(p.get('race_no', 0)):02d}"):
        raise Blocked("BLOCKED_JOIN", "Race ID/date/venue/race_no mismatch")
    if p.get("production_effect") is not False:
        raise Blocked("BLOCKED_PROOF", "Production isolation violated")
    if any(k in p for k in ("finish_order", "official_result", "payouts")):
        raise Blocked("BLOCKED_PROOF", "Post-race leakage found in prediction")
    runners = p.get("runners", [])
    nums = [int(x["horse_no"]) for x in runners]
    if len(nums) < 5 or len(nums) != len(set(nums)):
        raise Blocked("BLOCKED_JOIN", "Prediction horse numbers invalid")
    order = p.get("ability_order", [])
    if p.get("cold_start_no_form") is True:
        # All-debut entrants: preserve explicitly withheld ranks/top pick.
        # A result may be archived but is NOT an evaluable prediction.
        if p.get("top_pick") is not None or any(x.get("ability_rank") is not None for x in order):
            raise Blocked("BLOCKED_JOIN", "Cold-start abstention has unexpected ranking")
        # The frozen runners list also retains declared scratches (non_runner).
        # An all-debut abstention ranks only eligible runners; never manufacture
        # an ability-order entry for a frozen non-runner after the result.
        eligible_nums = sorted(int(x["horse_no"]) for x in runners if x.get("non_runner") is not True)
        if sorted(int(x["horse_no"]) for x in order) != eligible_nums:
            raise Blocked("BLOCKED_JOIN", "Cold-start eligible horse set differs from ability order")
    else:
        ranks = [x["ability_rank"] for x in order]
        if sorted(ranks) != list(range(1, len(ranks) + 1)):
            raise Blocked("BLOCKED_JOIN", "Prediction ability ranks invalid")
        if order[0]["horse_no"] != p["top_pick"]["horse_no"]:
            raise Blocked("BLOCKED_JOIN", "Top-pick not ability rank 1")
    return nums

def parse_official(soup, p):
    # Fail closed: only the actual NAR "競走成績" table, never past-race / compete tables.
    head = next((h for h in soup.find_all(["h2","h3","h4","h5"])
                 if "競走成績" in h.get_text(" ", strip=True) and "第" in h.get_text(" ", strip=True)), None)
    if head is None:
        raise Blocked("PENDING_OFFICIAL", "Official result heading not present")
    htext = head.get_text(" ", strip=True)
    date = dt.date.fromisoformat(p["date"])
    if clean(f"{date.year}年{date.month}月{date.day}日") not in clean(htext):
        raise Blocked("BLOCKED_PARSE", "Official page date mismatch")
    # NAR uses 帯広 in result headings, but frozen prediction labels it 帯広ば.
    # Apply only this explicit official alias; keep strict venue checking.
    official_venue = "帯広" if p["venue"] == "帯広ば" else p["venue"]
    if clean(official_venue) not in clean(htext):
        raise Blocked("BLOCKED_PARSE", "Official venue mismatch")
    if not re.search(r"第\s*" + str(int(p["race_no"])) + r"\s*競走", clean(htext)):
        raise Blocked("BLOCKED_PARSE", "Official race number mismatch")
    heading = head.find_next(["h2","h3","h4"])
    official_name = heading.get_text(" ", strip=True) if heading else None
    if official_name and clean(p["race_name"]) != clean(official_name):
        # NAR RaceList often abbreviates race names while RaceMarkTable uses the full name.
        # Keep exact date/venue/race_no/distance/horse-number checks; only tolerate
        # a verifiable unambiguous substring, including omitted reading parentheses.
        normalized = clean(re.sub(r"[（(][^）)]{1,16}[）)]", "", official_name))
        abbreviated = clean(p["race_name"])
        # NAR pre-race titles may begin with JRA-designation "J指", omitted
        # by official results. Ignore only this exact leading qualifier.
        normalized = re.sub(r"^J指", "", normalized)
        abbreviated = re.sub(r"^J指", "", abbreviated)
        # NAR result titles may add the edition (第N回), an optional 賞 before
        # the class label, or omit the 2歳 qualifier before オープン.
        # Allow only these known official-vs-card differences; race date,
        # course, race number, horse numbers and names are still joined strictly.
        def title_key(name):
            # NAR RaceList uses official shortened labels (J認/J交),
            # while RaceMarkTable spells out the same designation.
            # The surrounding date, venue, number, distance and runners
            # must still independently match before accepting a result.
            name = re.sub(r"^(?:JRA認定|J認|J交)", "", name)
            name = re.sub(r"JRA選定馬$", "", name)
            name = re.sub(r"^第[0-9]+回", "", name)
            # 2026-11-30: 結果ページだけに付く読みがな「(ことじ)」を除く（ひらがなだけの括弧に限る）
            name = re.sub(r"\([ぁ-ゖー]+\)", "", name)
            name = re.sub(r"賞(?=[ABC](?:[0-9]|特別))", "", name)
            # 2026-11-25: official "…賞Ａ特別" vs card "…Ａ"; 指定交流の括弧 [..]
            name = re.sub(r"(?<=[ABC])特別$", "", name)
            name = re.sub(r"\[[^\]]{1,10}\]", "", name)
            name = re.sub(r"】2歳(?=オープン)", "】", name)
            # Verified 2026-10-15 Sonoda 5R official vs card abbreviation.
            name = name.replace("セレクションハンデ", "セレクショ")
            name = re.sub(r"3歳以(?:上(?:特(?:別)?)?)?$", "", name)
            return name
        standard_name, card_name = title_key(normalized), title_key(abbreviated)
        def verified_short_title(full, shortened):
            # NAR RaceList sometimes truncates a long title (including at the
            # class boundary). Permit only a short *suffix* omission on each
            # side of an identical grade token, never arbitrary fuzzy matching.
            # Date/venue/R number/distance/horse numbers+names remain strict.
            # A grade token never directly follows another Latin letter, so
            # "C2" inside a title such as "JBC2026" is not a class label
            # (2026-11-02 Funabashi 12R: "JBC2026...まであと1日C1六七").
            # 2026-12-12: 切れた題名が級別に直接つながる形（"…FestivaC2"）も許す。
            # "JBC2026" は級別の直後が数字なので、直後が数字でないことで除く。
            grade = re.compile(r"[ABC][1-9](?![0-9])")
            f, s = grade.search(full), grade.search(shortened)
            if not f or not s or f.group() != s.group():
                return False
            before_f, before_s = full[:f.start()], shortened[:s.start()]
            after_f, after_s = full[f.start():], shortened[s.start():]
            return (len(before_s) >= 7
                    and before_f.startswith(before_s)
                    and 0 <= len(before_f) - len(before_s) <= 8
                    and after_f.startswith(after_s)
                    and 0 <= len(after_f) - len(after_s) <= 4)
        # NAR RaceList can truncate just the final closing parenthesis.
        # Other mismatches remain blocked by date/venue/R/distance/runners.
        # First retain meaningful parenthesized race qualifiers; stripping
        # parentheticals was intended for optional readings, not race identity.
        full_official_key = title_key(clean(official_name))
        full_card_key = title_key(clean(p["race_name"]))
        # In some NAR RaceList headings the race name is hard-truncated at
        # "3歳", while RaceMarkTable ends with "3歳以上特別". Accept only
        # that exact, bounded suffix expansion; date/venue/race number,
        # distance and official horse identity checks remain mandatory.
        clipped_age_suffix = (
            len(clean(p["race_name"])) >= 12
            and clean(p["race_name"]).endswith("3歳")
            and clean(official_name) == clean(p["race_name"]) + "以上特別"
        )
        # 2026-12-12: 結果ページ側の題名が「…Ｃ２一３歳以上」を「…Ｃ２一３」のように
        # 末尾の「3歳以上(特別)」の途中で切る場合（園田10R）。切れた先頭12字以上が
        # 完全に一致し、残りが「3歳以上(特別)」の続きだけのときに限り許す。
        _cardc, _offc = clean(p["race_name"]), clean(official_name)
        clipped_age_tail = any(
            len(_cardc) >= 12 and _cardc.endswith(tail[:k]) and _offc == _cardc + tail[k:]
            for tail in ("3歳以上特別", "3歳以上") for k in range(1, len(tail)))
        # 同じ題名の逆向き（公式側が切れている）
        clipped_age_tail = clipped_age_tail or any(
            len(_offc) >= 12 and _offc.endswith(tail[:k]) and _cardc == _offc + tail[k:]
            for tail in ("3歳以上特別", "3歳以上") for k in range(1, len(tail)))
        # NAR RaceList can clip the middle of a long 2/3-year-old title while
        # keeping the age token (2026-11-11 Nagoya 5R: "...コメッ2歳" for
        # "...コメット賞2歳特別"). Accept only: identical age token, the clipped
        # head (>=10 chars) is a prefix of the full title, and the omitted
        # part is at most 4 chars. Date/venue/R/distance/runners stay strict.
        def clipped_age_title(full, shortened):
            fa = re.search(r"([23]歳)(?:特別)?$", full)
            sa = re.search(r"([23]歳)(?:特別)?$", shortened)
            if not fa or not sa or fa.group(1) != sa.group(1):
                return False
            head_f, head_s = full[:fa.start()], shortened[:sa.start()]
            return (len(head_s) >= 10 and head_f.startswith(head_s)
                    and 0 < len(head_f) - len(head_s) <= 4)
        clipped_final_paren = (
            card_name.count("(") == card_name.count(")") + 1
            and (standard_name == card_name + ")"
                 or full_official_key == full_card_key + ")")
        )
        if clean(MANUAL_NAME_ALLOW.get(p.get("race_id"), "")) == clean(official_name):
            pass
        elif (standard_name != card_name and
                # 括弧つきの資格表記を残したまま、回数（第N回）を除くと完全一致
                # （2026-11-15 金沢8R「第74回 北國王冠…（地方全国交流）」）。
                full_official_key != full_card_key and
                not clipped_final_paren and
                not clipped_age_suffix and
                not clipped_age_tail and
                not clipped_age_title(standard_name, card_name) and
                not clipped_age_title(card_name, standard_name) and
                (len(card_name) < 6 or card_name not in standard_name) and
                not verified_short_title(standard_name, card_name)):
            raise Blocked("BLOCKED_JOIN", f"Race name differs: {official_name} != {p['race_name']}")
    body = soup.get_text(" ", strip=True)
    surface_match = re.search(r"(ダート|芝)\s*(\d{3,4})\s*[ｍm]", body)
    if not surface_match:
        raise Blocked("BLOCKED_PARSE", "Official surface/distance missing")
    official_surface, distance = surface_match.group(1), int(surface_match.group(2))
    # Banei's official 200m ダート is frozen as ばんえい; otherwise match
    # official 芝/ダート explicitly against the immutable prediction.
    frozen_surface = clean(p.get("surface"))
    if p["venue"] == "帯広ば":
        if frozen_surface != "ばんえい":
            raise Blocked("BLOCKED_JOIN", "Unexpected frozen Banei surface")
        expected_surface = "ダート"
    else:
        expected_surface = frozen_surface
    if (expected_surface not in ("芝", "ダート") or official_surface != expected_surface
            or distance != int(p["distance"])):
        raise Blocked("BLOCKED_JOIN", "Official distance/surface does not match prediction")
    # Banei publishes numeric track moisture, e.g. 馬場：1.0.
    # Never convert it to the four-grade thoroughbred going scale.
    if p["venue"] == "帯広ば":
        going_match = re.search(r"馬場[：:]\s*(\d{1,2}\.\d)", body)
    else:
        going_match = re.search(r"馬場[：:]\s*(良|稍重|重|不良)", body)
    if not going_match:
        raise Blocked("BLOCKED_PARSE", "Official going not found")
    if any(x in body for x in ("競走取り止め", "競走取止め", "競走不成立")):
        raise Blocked("CANCELLED_OFFICIAL", "Official page describes cancelled/void race")
    result_table = None
    for table in soup.find_all("table"):
        for tr in table.find_all("tr")[:5]:
            s = clean(tr.get_text(" ", strip=True))
            if all(v in s for v in ("着順", "馬番", "馬名")):
                result_table = table
                break
        if result_table:
            break
    if result_table is None:
        raise Blocked("BLOCKED_PARSE", "No verified finish-order table with 着順/馬番/馬名")
    rows = []
    for tr in result_table.find_all("tr"):
        cells = tr.find_all(["th","td"], recursive=False)
        if len(cells) < 10:
            continue
        horse_number = clean(cells[2].get_text(" ", strip=True))
        if not re.fullmatch(r"\d{1,2}", horse_number):
            continue
        raw_rank = clean(cells[0].get_text(" ", strip=True))
        name = cells[3].get_text(" ", strip=True)
        anchor = cells[3].find("a", href=re.compile("Horse", re.I))
        if anchor:
            name = anchor.get_text(" ", strip=True)
        if not name:
            raise Blocked("BLOCKED_PARSE", f"No horse name for #{horse_number}")
        rank = int(raw_rank) if re.fullmatch(r"\d{1,2}", raw_rank) else None
        special = next((code for code in ("出走取消", "競走除外", "競走中止", "失格", "降着", "取消", "除外", "中止")
                        if code in raw_rank), None)
        # For a horse that stopped mid-race, NAR may leave the finish-rank
        # cell blank and put the explicit "中止" in the 着差 column instead.
        if rank is None and special is None and raw_rank == "" and len(cells) > 11:
            margin = clean(cells[11].get_text(" ", strip=True))
            if margin in ("中止", "競走中止"):
                special = "競走中止"
                raw_rank = f"競走中止（着差欄:{margin}）"
            elif margin == "失格":
                # Disqualified horse: rank cell blank, "失格" in the margin column
                # (seen at Obihiro 2026-11-14 R2, finish time still shown).
                special = "失格"
                raw_rank = f"失格（着差欄:{margin}）"
        if rank is None and special is None:
            cells_txt = " | ".join(clean(c.get_text(" ", strip=True)) for c in cells)
            raise Blocked("BLOCKED_PARSE", f"Unrecognized finish status: {raw_rank} [row #{horse_number}: {cells_txt}]")
        rows.append({"horse_no": int(horse_number), "horse_name": name, "finish_position": rank,
                     "official_disposition": special, "raw_finish": raw_rank,
                     "finish_time": cells[10].get_text(" ", strip=True) if len(cells) > 10 else None})
    if len(rows) < 5:
        raise Blocked("BLOCKED_PARSE", f"Insufficient actual finish-order entries: {len(rows)}")
    nos = [x["horse_no"] for x in rows]
    if len(set(nos)) != len(nos):
        raise Blocked("BLOCKED_JOIN", "Duplicate official horse numbers")
    ranks = [x["finish_position"] for x in rows if x["finish_position"] is not None]
    if 1 not in ranks or any(k > len(rows) for k in ranks):
        raise Blocked("BLOCKED_JOIN", "Official finish ranks are invalid")
    # NAR may report legitimate dead heats: equal rank allowed, but evidence is retained.
    return {"official_race_name": official_name, "distance": distance,
            "going": going_match.group(1), "finish_order": rows,
            "official_splits": None,
            "dead_heat_positions": [r for r, c in Counter(ranks).items() if c > 1]}

def joined(p, official):
    pred = {int(x["horse_no"]): x for x in p["runners"]}
    actual = {int(x["horse_no"]): x for x in official["finish_order"]}
    unknown = sorted(actual.keys() - pred.keys())
    missing = sorted(pred.keys() - actual.keys())
    if unknown or missing:
        raise Blocked("BLOCKED_JOIN", f"Runner mismatch: official_only={unknown}, prediction_only={missing}")
    mismatched = [(no, pred[no]["horse_name"], x["horse_name"])
                  for no, x in actual.items() if clean(x["horse_name"]) != clean(pred[no]["horse_name"])]
    if mismatched:
        raise Blocked("BLOCKED_JOIN", f"Horse name discrepancy: {mismatched}")
    return actual

def make_review(p, result):
    actual = joined(p, result)
    top = p["top_pick"]
    top_finish = actual[int(top["horse_no"])]["finish_position"] if top is not None else None
    rank_cmp = []
    for x in p["ability_order"]:
        no = int(x["horse_no"])
        observed = actual[no]
        rank_cmp.append({"horse_no": no, "horse_name": x["horse_name"],
                         "predicted_rank": x["ability_rank"],
                         "actual_finish": observed["finish_position"],
                         "official_disposition": observed["official_disposition"]})
    evaluable = top_finish is not None
    return {"race_id": p["race_id"], "date": p["date"], "venue": p["venue"],
            "prediction_path": result["prediction_path"],
            "result_path": f"local_racing_shadow_v1/results/{p['date']}/{p['race_id']}.json",
            "prediction_sha256": result["prediction_sha256"],
            "proof_commit": result["proof_commit"], "top_pick": top,
            "actual_top_pick_finish": top_finish, "rank_comparison": rank_cmp,
            "hit_metrics": {"evaluable": evaluable, "top_pick_win": int(top_finish == 1) if evaluable else None,
                            "top_pick_top3": int(top_finish <= 3) if evaluable else None,
                            "top_pick_rank_error": abs(top_finish-1) if evaluable else None},
            "diagnostics": [{"classification": "evidence", "finding": "Official finishing position compared against frozen pre-race ranking"},
                            {"classification": "unknown", "finding": "Pre-race pace cannot be validated from finish order alone"}],
            "known_limitations": ["No post-race hindsight adjustment to the pre-race ranking",
                                  "Single-day sample cannot establish transferable effects",
                                  "Official incident narratives and bias not independently verified",
                                  "Official splits are not interpreted unless separately verified"],
            "predicted_pace": p.get("pace"), "official_pace_evidence": None,
            "source_urls": [result["official_source_url"], result["source_evidence"]["race_list_url"]],
            "review_status": "VERIFIED"}

def validate_existing(p, result, review, pred_path, sha, proof_commit):
    expected = f"local_racing_shadow_v1/predictions/{p['date']}/{p['race_id']}.json"
    if result.get("prediction_path") != expected or result.get("prediction_sha256") != sha or result.get("proof_commit") != proof_commit:
        raise Blocked("BLOCKED_CONFLICT", "Existing result provenance disagrees with immutable prediction")
    if result.get("race_id") != p["race_id"] or result.get("status") != "OFFICIAL_CONFIRMED":
        raise Blocked("BLOCKED_CONFLICT", "Existing result identity/status invalid")
    joined(p, result)
    fresh = make_review(p, result)
    if review != fresh:
        raise Blocked("BLOCKED_CONFLICT", "Existing review content differs from reproducible review")
    return True

def check_race_list(p, cache):
    venue = p["venue"]
    if venue in cache:
        return cache[venue]
    code = CODES.get(venue)
    if code is None:
        raise Blocked("BLOCKED_FETCH", f"Unknown NAR venue code for {venue}")
    soup, url = http_html("RaceList", {"k_babaCode":code, "k_raceDate":p["date"].replace("-", "/")})
    text = clean(soup.get_text(" ", strip=True))
    d = dt.date.fromisoformat(p["date"])
    if clean(f"{d.year}年{d.month}月{d.day}日") not in text:
        raise Blocked("BLOCKED_FETCH", "RaceList official date mismatch")
    cache[venue] = url
    return url

def run(date, only_id):
    cfg = jread(ROOT / "config.json")
    if cfg.get("production_effect") is not False:
        raise RuntimeError("JRA isolation invariant invalid")
    assert cfg["prompts"]["post_race"] == "local_racing_shadow_v1/shadow_review_prompt_v0_2.txt"
    enabled = {k: v["label"] for k, v in cfg["venues"].items() if v.get("enabled")}
    pred_paths = sorted((ROOT / "predictions" / date).glob("*.json"))
    if not pred_paths:
        raise RuntimeError(f"BLOCKED_NO_PREDICTIONS {date}")
    if len({p.stem for p in pred_paths}) != len(pred_paths):
        raise RuntimeError("Duplicate prediction path")
    prior_shas = {str(path): sha256(path) for path in pred_paths}
    statuses, validated = {}, {}
    cache = {}
    for path in pred_paths:
        p = jread(path)
        rid = path.stem
        if only_id and rid != only_id:
            statuses[rid] = {"status": "NOT_SELECTED", "reason": "Explicit single-race retry", "result_path": None, "review_path": None}
            continue
        result_path = ROOT / "results" / date / path.name
        review_path = ROOT / "reviews" / date / path.name
        entry = {"status": "PENDING", "reason": None, "result_path": None, "review_path": None}
        try:
            validate_prediction(path, p, date, enabled)
            proof_commit = git_proof(path, p)
            digest = prior_shas[str(path)]
            if review_path.exists() and not result_path.exists():
                raise Blocked("BLOCKED_CONFLICT", "Review exists without result")
            if result_path.exists():
                result = jread(result_path)
                if result.get("status") == "CANCELLED_OFFICIAL":
                    if review_path.exists():
                        raise Blocked("BLOCKED_CONFLICT", "Cancelled race unexpectedly has a review")
                    if (result.get("prediction_sha256") != digest
                            or result.get("proof_commit") != proof_commit
                            or result.get("prediction_path") != str(path)
                            or result.get("finish_order") != []):
                        raise Blocked("BLOCKED_CONFLICT", "Official cancellation proof mismatch")
                    entry.update(status="CANCELLED_OFFICIAL", reason="Official race cancellation",
                                 result_path=str(result_path), review_path=None)
                elif review_path.exists():
                    validate_existing(p, result, jread(review_path), path, digest, proof_commit)
                    entry.update(status="SKIPPED_VERIFIED", reason=None, result_path=str(result_path),
                                 review_path=str(review_path))
                else:
                    if result.get("prediction_sha256") != digest or result.get("proof_commit") != proof_commit:
                        raise Blocked("BLOCKED_CONFLICT", "Existing result provenance mismatch")
                    joined(p, result)
                    review = make_review(p, result)
                    write_distinct(review_path, review)
                    entry.update(status="COMPLETED", reason="Resumed review from verified stored result",
                                 result_path=str(result_path), review_path=str(review_path))
            else:
                list_url = check_race_list(p, cache)
                code = CODES[p["venue"]]
                soup, url = http_html("RaceMarkTable", {"k_babaCode":code,
                                   "k_raceDate":date.replace("-", "/"), "k_raceNo":p["race_no"]})
                parsed = parse_official(soup, p)
                joined(p, parsed)
                result = {"race_id": rid, "date": date, "venue": p["venue"], "race_no": p["race_no"],
                          "official_race_name": parsed["official_race_name"], "official_distance": parsed["distance"],
                          "official_source_url": url, "official_observed_at": now(),
                          "official_going": parsed["going"], "status": "OFFICIAL_CONFIRMED",
                          "finish_order": parsed["finish_order"], "official_splits": parsed["official_splits"],
                          "dead_heat_positions": parsed["dead_heat_positions"],
                          "prediction_path": str(path), "prediction_sha256": digest,
                          "proof_commit": proof_commit,
                          "source_evidence": {"race_list_url": list_url, "race_mark_table_url": url,
                                              "official_confirmed_at": now()},
                          "validation": {"race_identity": True, "all_horse_numbers_joined": True,
                                         "horse_names_match": True, "prediction_immutable": True}}
                review = make_review(p, result)
                write_distinct(result_path, result)
                write_distinct(review_path, review)
                entry.update(status="COMPLETED", reason=None, result_path=str(result_path),
                             review_path=str(review_path), source_url=url)
            if entry["status"] in ("COMPLETED", "SKIPPED_VERIFIED"):
                validated[rid] = {"p": p, "result": result, "review": jread(review_path),
                                  "distance": p.get("distance")}
        except Blocked as ex:
            entry.update(status=ex.state, reason=str(ex))
        except Exception as ex:
            entry.update(status="BLOCKED_IMPLEMENTATION", reason=f"{type(ex).__name__}: {ex}")
        statuses[rid] = entry
        print(f"{rid}: {entry['status']} {entry.get('reason') or ''}", flush=True)
    if only_id:
        # A single-race retry still regenerates summary using all previously verified review files.
        for path in pred_paths:
            rid = path.stem
            if rid in validated or statuses[rid]["status"] != "NOT_SELECTED":
                continue
            p = jread(path)
            try:
                validate_prediction(path, p, date, enabled)
                proof_commit = git_proof(path, p)
                rpath = ROOT / "results" / date / path.name
                vpath = ROOT / "reviews" / date / path.name
                if not (rpath.exists() and vpath.exists()):
                    raise Blocked("PENDING_OFFICIAL", "Unprocessed on single-race retry")
                result, review = jread(rpath), jread(vpath)
                validate_existing(p, result, review, path, prior_shas[str(path)], proof_commit)
                validated[rid] = {"p": p, "result": result, "review": review,
                                  "distance": p.get("distance")}
                statuses[rid] = {"status": "SKIPPED_VERIFIED", "reason": "Previously verified",
                                 "result_path": str(rpath), "review_path": str(vpath)}
            except Blocked as ex:
                statuses[rid] = {"status": ex.state, "reason": str(ex),
                                 "result_path": None, "review_path": None}
    if any(sha256(path) != old for path, old in ((Path(k),v) for k,v in prior_shas.items())):
        raise RuntimeError("FAIL: prediction SHA-256 changed during post-race operation")
    completed = [x for x in statuses.values() if x["status"] == "COMPLETED"]
    skipped = [x for x in statuses.values() if x["status"] == "SKIPPED_VERIFIED"]
    blocked = [x for x in statuses.values() if x["status"].startswith("BLOCKED")]
    pending = [x for x in statuses.values() if x["status"].startswith("PENDING")]
    valid_proof_count = len(validated) + sum(1 for x in blocked if x["status"] != "BLOCKED_PROOF" and x["status"] != "BLOCKED_JOIN")
    # Eligible category reconciliation follows mutually exclusive completion/blocked/pending.
    eligible_ids = [rid for rid, x in statuses.items() if x["status"] != "BLOCKED_PROOF"]
    for rid in eligible_ids:
        if statuses[rid]["status"] == "NOT_SELECTED":
            raise RuntimeError("NOT_SELECTED remained unresolved after retry")
    c_venues, c_dists = defaultdict(list), defaultdict(list)
    for v in validated.values():
        c_venues[v["p"]["venue"]].append(v["review"])
        c_dists[str(v["distance"])].append(v["review"])
    def agg(reviews):
        metrics = [r["hit_metrics"] for r in reviews if r["hit_metrics"]["evaluable"]]
        n = len(metrics)
        return {"reviewed": len(reviews), "evaluable": n, "top_pick_wins": sum(m["top_pick_win"] for m in metrics),
                "top_pick_top3": sum(m["top_pick_top3"] for m in metrics),
                "win_rate": round(sum(m["top_pick_win"] for m in metrics)/n,6) if n else None,
                "top3_rate": round(sum(m["top_pick_top3"] for m in metrics)/n,6) if n else None,
                "mean_absolute_top_pick_rank_error": round(sum(m["top_pick_rank_error"] for m in metrics)/n,6) if n else None,
                "small_sample_warning": n < 30}
    global_agg = agg([v["review"] for v in validated.values()])
    summary = {"schema_version": 1, "date": date, "scope": "predictions_with_valid_proof_only",
               "expected_predictions": len(pred_paths), "eligible_predictions": len(eligible_ids),
               "completed_reviews": len(completed), "pending": len(pending), "blocked": len(blocked),
               "skipped_existing": len(skipped), "by_venue": {k: agg(v) for k,v in sorted(c_venues.items())},
               "by_distance": {k: agg(v) for k,v in sorted(c_dists.items())},
               "top_pick_win_rate": global_agg["win_rate"],
               "top_pick_top3_rate": global_agg["top3_rate"],
               "ranking_error_summary": {"top_pick_mean_absolute_rank_error": global_agg["mean_absolute_top_pick_rank_error"],
                                         "evaluable_n": global_agg["evaluable"]},
               "reviewed_races": len(validated), "summary": global_agg,
               "evidence_based_findings": ["Frozen ability rank compared with NAR official result without hindsight adjustment"],
               "uncertainties": ["Small one-day sample; no JRA transfer", "Pace and race incident effects not externally verified"],
               "coverage_gaps": [], "reconciliation": {
                   "eligible_equals_categories": len(eligible_ids) == len(completed)+len(pending)+
                       len([x for x in blocked if x not in [] and x["status"] != "BLOCKED_PROOF"])+len(skipped),
                   "review_ids": sorted(validated), "unresolved_ids": sorted(set(statuses) - set(validated)),
                   "ineligible_proof_ids": sorted(rid for rid,x in statuses.items() if x["status"] == "BLOCKED_PROOF")}}
    analysis_path = ROOT / "analysis" / f"{date}-summary.json"
    if analysis_path.exists():
        old_summary = jread(analysis_path)
        # No new evidence or coverage: preserve byte-identical daily summary on retries.
        if (old_summary.get("reconciliation", {}).get("review_ids") == summary["reconciliation"]["review_ids"]
            and old_summary.get("reconciliation", {}).get("unresolved_ids") == summary["reconciliation"]["unresolved_ids"]
            and old_summary.get("summary") == summary["summary"]):
            summary = old_summary
    write_distinct(analysis_path, summary, mutable=True)
    diagnostics = {"schema_version": 1, "date": date, "prompt": cfg["prompts"]["post_race"],
                   "expected_predictions": len(pred_paths), "completed_or_verified": len(validated),
                   "total_unresolved": len(pred_paths)-len(validated), "races": statuses,
                   "retry_only_race_ids": sorted(set(statuses)-set(validated)),
                   "status": "SUCCESS" if len(validated) == len(pred_paths) and summary["reconciliation"]["eligible_equals_categories"] else "PARTIAL"}
    diag_path = ROOT / "diagnostics" / f"{date}-postrace-run.json"
    if diag_path.exists():
        old_diag = jread(diag_path)
        unresolved_ids = set(diagnostics["retry_only_race_ids"])
        previous_unresolved = {k: v for k, v in old_diag.get("races", {}).items()
                               if k in unresolved_ids}
        current_unresolved = {k: v for k, v in statuses.items() if k in unresolved_ids}
        if (old_diag.get("completed_or_verified") == len(validated)
            and old_diag.get("retry_only_race_ids") == diagnostics["retry_only_race_ids"]
            and previous_unresolved == current_unresolved):
            diagnostics = old_diag
    write_distinct(diag_path, diagnostics, mutable=True)
    print(json.dumps({"date":date,"completed_or_verified":len(validated),"unresolved":len(pred_paths)-len(validated),
                      "diagnostics":str(diag_path),"status":diagnostics["status"]},ensure_ascii=False))
    return 0 if diagnostics["status"] == "SUCCESS" else 2

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=(dt.datetime.now(JST).date()-dt.timedelta(days=1)).isoformat())
    parser.add_argument("--race-id", default=None)
    args = parser.parse_args()
    try:
        sys.exit(run(args.date,args.race_id))
    except Exception as ex:
        print(f"BLOCKED_IMPLEMENTATION: {type(ex).__name__}: {ex}", file=sys.stderr)
        sys.exit(3)
