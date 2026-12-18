"""Open ONE GitHub Issue per Claude-track experiment that reached its decision threshold (idempotent by title).
The user answers A/B/C in the chat; the Issue is only the notification. Research only; nothing is bought or changed."""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "claude-experiment-ready"


def needed(exp: dict) -> list[dict]:
    out = []
    p = exp.get("pace", {})
    if p.get("state") == "ready_for_decision":
        out.append({"title": "[Claude単独] 位置取りの補正：判定できます",
                    "body": (f"Claudeの予想 {p['pairs']} レースで、位置取りの補正あり・なしを比べました。\n\n"
                             f"- 勝ち馬に付けた確率の平均的な外れ具合（小さいほど良い）：補正なし {p['mean_log_loss_base']:.3f} → 補正あり {p['mean_log_loss_pace']:.3f}\n"
                             f"- 良くなったレース {p['races_improved']}／悪くなったレース {p['races_worse']}\n\n"
                             "チャットで A（採用してClaudeの予想に反映）／B（もう少し続ける）／C（採用しない）のどれかを伝えてください。\n"
                             "※ ChatGPT側の結果とは別枠です。研究用で、購入はしません。")})
    g = exp.get("going", {})
    if g.get("state") == "ready_for_decision":
        out.append({"title": "[Claude単独] 馬場の補正：判定できます",
                    "body": (f"Claudeの予想 {g['pairs']} レースで、馬場の補正あり・なしを比べました。\n\n"
                             f"- 勝ち馬に付けた確率の平均的な外れ具合（小さいほど良い）：補正なし {g['mean_log_loss_base']:.3f} → 補正あり {g['mean_log_loss_going']:.3f}\n"
                             f"- 良くなったレース {g['races_improved']}／悪くなったレース {g['races_worse']}\n\n"
                             "チャットで A（採用してClaudeの予想に反映）／B（もう少し続ける）／C（採用しない）のどれかを伝えてください。\n"
                             "※ ChatGPT側の結果とは別枠です。研究用で、購入はしません。")})
    pf = exp.get("portfolio", {})
    if pf.get("state") == "ready_for_decision" and pf.get("summary"):
        c, m = pf["summary"]["claude_own"], pf["summary"]["mechanical_rule"]
        out.append({"title": "[Claude単独] 1頭への偏り是正：判定できます",
                    "body": (f"Claudeの予想 {pf['pairs']} レースで、Claude自身が作った買い目と、同じ予想・同じオッズから機械ルールで作った買い目を比べました（仮想・購入なし）。\n\n"
                             f"- 回収率：Claude自身 {c['roi']} ／ 機械ルール {m['roi']}\n- 的中レース：Claude自身 {c['hit_races']} ／ 機械ルール {m['hit_races']}\n\n"
                             "チャットで A（機械ルールを採用）／B（もう少し続ける）／C（採用しない）のどれかを伝えてください。")})
    mw = exp.get("marks_wide", {})
    if mw.get("state") == "ready_for_decision" and mw.get("summary"):
        c, m = mw["summary"]["claude_own"], mw["summary"]["marks_wide"]
        out.append({"title": "[Claude単独] 上位3頭のワイド：判定できます",
                    "body": (f"Claudeの予想 {mw['pairs']} レースで、Claude自身の買い目と、◎○▲のワイド3点（各100円）を比べました（仮想・購入なし）。\n\n"
                             f"- 回収率：Claude自身 {c['roi']} ／ 上位3頭のワイド {m['roi']}\n- 的中レース：Claude自身 {c['hit_races']} ／ 上位3頭のワイド {m['hit_races']}\n"
                             f"- 使った金額：Claude自身 {c['stake_yen']}円 ／ 上位3頭のワイド {m['stake_yen']}円\n\n"
                             "チャットで A（買い方に取り入れる案を作る）／B（もう少し続ける）／C（採用しない）のどれかを伝えてください。")})
    mr = exp.get("market_residual", {})
    if mr.get("state") == "ready_for_decision":
        out.append({"title": "[Claude単独] オッズ土台の補正モデル：判定できます",
                    "body": (f"Claudeの予想 {mr['pairs']} レースで、朝のオッズを土台にした補正モデル（Issue #510 で登録）と比べました。\n\n"
                             f"- 勝ち馬に付けた確率の平均的な外れ具合（小さいほど良い）：Claude自身 {mr['mean_log_loss_claude']:.3f} ／ 朝のオッズだけ {mr['mean_log_loss_odds_only']:.3f} ／ 補正モデル {mr['mean_log_loss_challenger']:.3f}\n"
                             f"- 補正モデルが良かったレース：Claude自身より {mr['races_better_than_claude']}、オッズだけより {mr['races_better_than_odds_only']}\n\n"
                             "過去データでの差は1レースあたり0.01ほどで、20レースでは偶然と区別しにくい点に注意してください。\n"
                             "チャットで A（STEP1 に取り入れる案を作る）／B（もう少し続ける）／C（採用しない）のどれかを伝えてください。研究用で、購入はしません。")})
    fd = exp.get("first_distance", {})
    if fd.get("state") == "ready_for_review":
        e, kn = fd["groups"]["extension"], fd["groups"]["known"]
        out.append({"title": "[Claude単独] 2歳・初めての距離（延長）：確認できます",
                    "body": (f"Claudeの予想で、2歳戦の『初めての距離（延長）』の馬が {e['horses']} 頭分（{e['races']} レース）たまりました。\n\n"
                             f"- 予想した勝ちの数（確率の合計）：{e['predicted_wins']}／実際の勝ち：{e['actual_wins']}（実際÷予想 {e['ratio']}、95%の幅 {e['ratio_95']}）\n"
                             f"- 比べる相手（同じ距離を走ったことがある馬）：予想 {kn['predicted_wins']}／実際 {kn['actual_wins']}（実際÷予想 {kn['ratio']}）\n\n"
                             "実際÷予想が1より大きく、幅も1を超えていれば、Claudeが割り引きすぎています（手順書 claude-v1.1 以降の効果の確認）。\n"
                             "チャットで A（さらに強める）／B（このまま）／C（ルールを外す）のどれかを伝えてください。過去データでは、市場はこの条件をほぼ織り込み済みでした。")})
    for k, r in (exp.get("experience", {}).get("regimes") or {}).items():
        if r.get("state") == "ready_for_review":
            name = {"E0": "0戦", "E1": "1〜3戦", "E2": "4戦以上"}[k]
            out.append({"title": f"[Claude単独] 若駒（{name}）：確認できます",
                        "body": (f"Claudeの予想で、{name}の馬が {r['horses']} 頭分（{r['races']} レース）たまりました。\n\n"
                                 f"- 予想した勝ちの数（確率の合計）：{r['predicted_wins']}\n- 実際の勝ち：{r['actual_wins']}\n\n"
                                 "予想と実際のずれを確認して、補正を作るか決めます。チャットで A（補正案を作る）／B（もう少し集める）／C（見送り）を伝えてください。")})
    return out


def existing_titles() -> set[str]:
    r = subprocess.run(["gh", "api", f"repos/{subprocess.check_output(['gh','repo','view','--json','nameWithOwner','-q','.nameWithOwner'], text=True).strip()}/issues?state=all&labels={LABEL}&per_page=100", "--jq", ".[].title"],
                       capture_output=True, text=True, check=True)
    return {x for x in r.stdout.splitlines() if x}


def main():
    exp = json.loads((ROOT / "docs/data/predictors/claude_experiments_v1.json").read_text(encoding="utf-8"))
    todo = needed(exp)
    if not todo:
        print("no Claude-track experiment is ready"); return
    have = existing_titles()
    for it in todo:
        if it["title"] in have:
            print("already opened:", it["title"]); continue
        subprocess.run(["gh", "issue", "create", "--title", it["title"], "--body", it["body"], "--label", LABEL], check=True)
        print("opened:", it["title"])


if __name__ == "__main__":
    main()
