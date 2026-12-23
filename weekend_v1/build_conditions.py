#!/usr/bin/env python3
"""研究の条件（Claude・ChatGPT）を1つのファイルにまとめる（研究のみ・読み物用）。
  python3 -m weekend_v1.build_conditions [--handoff <非公開 research/jra-win-roi>]
出力：weekend_v1/research_conditions_v1.json
- Claude：combo_screen_v1 で最終確認まで残った13条件（combo_screen_v1/live/conditions_v1.json）。前走度外視の K8 は入れない（2026-12-22 ユーザー決定）。
- ChatGPT：非公開リポジトリ research/jra-win-roi の HANDOFF.md と REGISTER-20261222.md の候補を**写しただけ**（定義は変えない）。
  対象＝台帳の「優先して追跡する条件」B01・B02・E01、5分類の「優先追試」F55〜F59・F63・F72、「既出」F73〜F75。
  過去の成績の数字も台帳から写す（ChatGPT の集計。こちらでは再集計していない）。
- 金曜に分からない情報（当日の馬体重・確定人気・確定オッズ）は needs_day に書く。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "research_conditions_v1.json"

GPT_SRC = "ChatGPT の研究（非公開リポジトリ research/jra-win-roi の HANDOFF.md・REGISTER-20261222.md、2026-12-22）"
GPT_STATUS = "探索段階・未検証（すべて過去データを見て抽出した研究候補。ChatGPT 自身も正式採用なし・独立検証なしとしている）"

# ChatGPT の条件（台帳の文をそのまま写す。past も台帳の数字）
GPT = [
    {"id": "B01", "side": "買い", "group": "優先して追跡する条件",
     "definition": "521kg以上で父ダンチヒ系または100m超の距離短縮。前走距離判明かつ単勝50倍以上100倍未満。両方該当でも1点。",
     "past": "2018-01-06〜2026-12-20：608走16的中、単回187.48%、上位3払戻除外139.74%。2018〜23年78.83%、2024〜26年386.09%",
     "needs_day": ["当日の馬体重", "単勝オッズ（確定）"]},
    {"id": "B02", "side": "買い", "group": "優先して追跡する条件",
     "definition": "前走芝→今回ダート・1〜3番人気・父サドラーズウェルズ系。",
     "past": "109頭112走、29-14-15-54、単回122.77%・複回96.61%、上位3払戻除外97.61%",
     "needs_day": ["確定人気"]},
    {"id": "E01", "side": "消し（三連複の相手から外す）", "group": "優先して追跡する条件",
     "definition": "前走芝→今回ダートで過去にダート経験があり3着内歴なし。該当馬が2〜3番人気にいて1番人気は非該当。三連複の相手から該当馬を外す。",
     "past": "152レースで611点削減・16的中逸失、損益34,280円改善（残した909点は24,600円の赤字）",
     "needs_day": ["確定人気"]},
    {"id": "F55", "side": "危険な人気馬", "group": "5分類・優先追試",
     "definition": "芝→ダート × 1〜3番人気", "past": "全期間 768-527-411-2112 単回82.44% 複回80.65%／22〜26年 434-303-221-1159 単回81.81% 複回82.29%",
     "needs_day": ["確定人気"]},
    {"id": "F56", "side": "危険な人気馬", "group": "5分類・優先追試",
     "definition": "芝→ダート × 1401〜1800m × 1〜3番人気", "past": "全期間 387-272-193-1102 単回79.42% 複回78.35%／22〜26年 216-164-108-611 単回78.87% 複回81.01%",
     "needs_day": ["確定人気"]},
    {"id": "F57", "side": "危険な人気馬", "group": "5分類・優先追試",
     "definition": "斤量差1kg未満 × 芝→ダート × 1〜3番人気", "past": "全期間 446-324-249-1256 単回79.4% 複回79.17%／22〜26年 263-183-133-682 単回82.62% 複回81.7%",
     "needs_day": ["確定人気"]},
    {"id": "F58", "side": "危険な人気馬", "group": "5分類・優先追試",
     "definition": "距離差±100m内 × 芝→ダート × 1〜3番人気", "past": "全期間 305-222-160-879 単回76.32% 複回77.89%／22〜26年 178-134-92-489 単回75.99% 複回79.17%",
     "needs_day": ["確定人気"]},
    {"id": "F59", "side": "危険な人気馬", "group": "5分類・優先追試",
     "definition": "芝→ダート × 3歳 × 1〜3番人気", "past": "全期間 449-274-219-1204 単回85.63% 複回79.91%／22〜26年 256-156-126-675 単回84.43% 複回81.26%",
     "needs_day": ["確定人気"]},
    {"id": "F63", "side": "消し", "group": "5分類・優先追試",
     "definition": "439kg以下 × 芝→ダート", "past": "全期間 105-147-153-4785 単回37.62% 複回50.17%／22〜26年 61-80-76-2563 単回45.38% 複回48.29%",
     "needs_day": ["当日の馬体重"]},
    {"id": "F72", "side": "消し", "group": "5分類・優先追試",
     "definition": "間隔181日以上 × 乗替り × 10番人気以降", "past": "全期間 39-61-67-5591 単回46.95% 複回44.71%／22〜26年 20-30-27-2913 単回49.76% 複回43.87%",
     "needs_day": ["確定人気"]},
    {"id": "F73", "side": "買い（勝ち切り）", "group": "5分類・既出",
     "definition": "父ロードカナロア × 100m超短縮 × 1〜3番人気", "past": "全期間 218-119-110-337 単回106.25% 複回94.15%／22〜26年 115-67-64-178 単回101.77% 複回95.75%（上位3件除外96.46%）",
     "needs_day": ["確定人気"]},
    {"id": "F74", "side": "危険な人気馬", "group": "5分類・既出",
     "definition": "間隔181日以上 × 1〜3番人気", "past": "全期間 452-314-233-1284 単回76.45% 複回77.88%／22〜26年 259-176-135-721 単回76.04% 複回78.46%",
     "needs_day": ["確定人気"]},
    {"id": "F75", "side": "消し", "group": "5分類・既出",
     "definition": "2歳 × 間隔10日以内 × 10番人気以降", "past": "全期間 0-1-6-816 単回0% 複回17.89%／22〜26年 0-1-4-392 単回0% 複回32.12%",
     "needs_day": ["確定人気"]},
]
# ChatGPT の言葉の決まり（台帳・HANDOFF.md の記述どおり。判定のコードはこれに合わせる）
GPT_RULES = [
    "前走＝保存履歴のうち当日より前の先頭。前走距離・前走芝ダが分からない馬は、それを使う条件に入れない（B01 は「前走距離判明」が条件）",
    "芝→ダート＝前走芝・今回ダート。距離短縮＝前走距離−今回距離が100m超。距離差±100m内＝|前走距離−今回距離|≤100",
    "年齢＝開催年−馬ID冒頭4桁（ChatGPT の定義）。間隔＝今回の日付−前走の日付（日数）",
    "父系＝keiba-notes の sire_db_v1/lineage_v1.json の line_of（ChatGPT と同じ表）",
    "乗替り＝前走の騎手ID ≠ 今回の騎手ID。斤量差＝今回の斤量−前走の斤量",
    "人気・オッズ・馬体重は確定値（ChatGPT の集計どおり）。金曜の一覧では当日判定の欄に出し、前日オッズが取れたときだけ「前日オッズで仮判定」とする",
]


# 一覧の札に出す短い名前（定義は変えない。読み物で「何に当てはまったか」をぱっと見て分かるように。2026-12-23）
SHORT = {
    "C01": "未勝利・前走6〜9着・中4〜8週", "C02": "2勝クラスの3歳", "C03": "ダート×シアトルスルー系",
    "C04": "前走6〜9着・中4〜8週", "C05": "中距離・開催中盤の20〜50倍", "C06": "中距離・3歳・開催中盤の20〜50倍",
    "C07": "中距離・4〜9戦の20〜50倍", "C08": "外枠・前走大敗の人気薄", "C09": "ダート・開催中盤のシアトル系穴",
    "C10": "中4〜8週・同芝ダのシアトル系穴", "C11": "ダート・中4〜8週のシアトル系穴", "C12": "開催中盤のシアトル系穴",
    "C13": "中4〜8週のシアトル系穴",
    "B01": "大型馬（521kg〜）の50〜100倍", "B02": "芝→ダの上位人気・サドラー系", "E01": "芝→ダで凡走歴の2〜3番人気",
    "F55": "芝→ダの上位人気", "F56": "芝→ダ1401〜1800mの上位人気", "F57": "芝→ダ・斤量ほぼ同じの上位人気",
    "F58": "芝→ダ・同じ距離の上位人気", "F59": "芝→ダの3歳の上位人気", "F63": "小型馬（〜439kg）の芝→ダ",
    "F72": "半年休み・乗替りの人気薄", "F73": "カナロア産駒の距離短縮・上位人気", "F74": "半年休み明けの上位人気",
    "F75": "2歳の連闘の人気薄",
}


def build() -> dict:
    live = json.loads((ROOT / "combo_screen_v1/live/conditions_v1.json").read_text(encoding="utf-8"))["conditions"]
    out = []
    for c in live:
        fc = c["final_check"]
        day = []
        if c["odds_band"]:
            day.append("単勝オッズ（朝・確定）")
        if any(k["key"] == "pop_band" for k in c["cond"]):
            day.append("人気（朝のオッズの順位）")
        out.append({"id": c["id"], "source": "Claude", "side": "買い", "group": c["mode_name"],
                    "definition": c["label"] + ({"20-50:win": "（単勝20〜50倍）", "10+:win": "（単勝10倍以上）"}.get(c["mode"], "")),
                    "status": "最終確認（2025〜26年）まで残った。2026-12-26 から事前記録で追試中（combo_live_v1）",
                    "past": f"最終確認用（2025〜26年）：{fc['n']}走 {fc['wins']}勝、単勝 A/E {fc['ae']:.2f}［{fc['lo']:.2f}〜{fc['hi']:.2f}］、単勝回収率 {fc['roi'] * 100:.0f}%",
                    "link": "lab/combo-screen.html", "needs_day": day,
                    "spec": {"kind": "combo_live", "cond": c["cond"], "odds_band": c["odds_band"]}})
    for g in GPT:
        out.append({**{k: g[k] for k in ("id", "side", "group", "definition", "past", "needs_day")},
                    "source": "ChatGPT", "status": GPT_STATUS, "link": None, "spec": {"kind": "gpt", "id": g["id"]}})
    for c in out:
        c["short"] = SHORT[c["id"]]
    return {"schema": "research_conditions_v1", "note": "研究中の条件。成績を約束するものではなく、馬券の推奨ではない",
            "sources": {"Claude": "keiba-notes combo_screen_v1（README.md で事前登録）", "ChatGPT": GPT_SRC},
            "chatgpt_rules": GPT_RULES, "conditions": out}


def main():
    OUT.write_text(json.dumps(build(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
