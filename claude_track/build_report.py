"""Claude の予想の詳細ページを作る。出力: docs/claude-reports/<race_id>.html
中身は、保存済みの予想（STEP1・STEP2）と、あれば回顧・結果。保存済みの予想は書き換えない。
結果・反省は、見たくない人のために折りたたむ。"""
from __future__ import annotations
import json
from html import escape as _esc
from pathlib import Path
from claude_track import score_claude as sc

ROOT = Path(__file__).resolve().parents[1]
CSS = ("main{padding:24px 0}.sheet{background:#fff;border:1px solid #e5e5ea;border-radius:14px;padding:16px;margin:0 0 14px}"
       ".sheet h2{margin:0 0 10px;font-size:18px}.eyebrow.dark{color:#71717a;font-size:12px;font-weight:700;margin:0 0 4px}"
       ".tbl{width:100%;border-collapse:collapse;font-size:14px}.tbl th,.tbl td{border-bottom:1px solid #eee;padding:7px 6px;text-align:left;vertical-align:top}"
       ".tbl td.n{text-align:right;white-space:nowrap}.mk{font-weight:700;font-size:16px}.top li{margin:0 0 8px}.muted{color:#71717a;font-size:13px}"
       ".wrapx{overflow-x:auto}details.sp{background:#fff;border:1px solid #e5e5ea;border-radius:14px;padding:12px 16px;margin:0 0 14px}details.sp summary{font-weight:700;cursor:pointer}")


def e(v):
    return _esc(str(v if v is not None else ""))


def pct(x):
    return "—" if x is None else f"{x*100:.1f}%"


def yen(n):
    return "—" if n is None else f"{int(n):,}円"


def render(p: dict, s2: dict | None, review: dict | None, res: dict | None, scored: dict | None) -> str:
    horses = sorted(p.get("horses", []), key=lambda h: (sc.MARKS.index(h["mark"]) if h.get("mark") in sc.MARKS else 99, -(h.get("win_prob") or 0)))
    marked = [h for h in horses if h.get("mark")]
    h = [f'<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>{e(p.get("race_name",""))} Claudeの予想</title><link rel="stylesheet" href="../assets/style.css"><style>{CSS}</style></head><body>'
         f'<header class="hero"><div class="wrap"><p class="eyebrow">{e(p.get("date",""))} · {e(p.get("venue",""))}</p><h1>{e(p.get("race_name",""))} Claudeの予想</h1>'
         f'<p class="lead">予想の版 {e(p.get("prompt_version") or "—")}　発走前の保存 {e(p.get("generated_at") or "—")}　オッズは見ずに評価</p></div></header><main class="wrap">']
    h.append('<section class="sheet"><p class="eyebrow dark">STEP1</p><h2>本紙印</h2><ul class="top" style="padding-left:18px">'
             + "".join(f'<li><span class="mk">{e(x["mark"])}</span> {e(x["no"])} {e(x.get("name",""))}　<span class="muted">能力{e(x.get("ability","—"))}・勝率{pct(x.get("win_prob"))}</span><br>{e(x.get("reason",""))}</li>' for x in marked)
             + '</ul></section>')
    gf = p.get("going_forecast")
    if gf:
        pr = gf.get("probs", {})
        h.append('<section class="sheet"><p class="eyebrow dark">TRACK</p><h2>馬場の予測</h2><p><b>' + " / ".join(f"{e(k)} {pct(v)}" for k, v in pr.items()) + f'</b></p><p class="muted">最も可能性が高い：{e(gf.get("most_likely",""))}（朝の公式発表・含水率・気象庁の実測から計算した目安です）</p></section>')
    h.append('<section class="sheet"><p class="eyebrow dark">ALL</p><h2>全頭の評価</h2><div class="wrapx"><table class="tbl"><tr><th>馬番</th><th>馬名</th><th>印</th><th>能力</th><th>勝率</th><th>3着内</th><th>根拠</th></tr>'
             + "".join(f'<tr><td class="n">{e(x["no"])}</td><td>{e(x.get("name",""))}</td><td>{e(x.get("mark") or "")}</td><td>{e(x.get("ability",""))}</td><td class="n">{pct(x.get("win_prob"))}</td><td class="n">{pct(x.get("top3_prob"))}</td><td>{e(x.get("reason",""))}</td></tr>' for x in sorted(p.get("horses", []), key=lambda z: z["no"]))
             + '</table></div></section>')
    if s2:
        bets = s2.get("bets", [])
        body = ("".join(f'<tr><td>{e(b["type"])}</td><td>{e("→".join(map(str,b["selection"])) if b["type"] in ("馬単","三連単") else "-".join(map(str,b["selection"])))}</td><td class="n">{yen(b.get("stake_yen"))}</td><td class="n">{e(b.get("market_odds","—"))}</td><td>{e(b.get("reason",""))}</td></tr>' for b in bets)
                if bets else "")
        h.append('<section class="sheet"><p class="eyebrow dark">STEP2</p><h2>買い目（仮想）</h2>'
                 + (f'<div class="wrapx"><table class="tbl"><tr><th>券種</th><th>組番</th><th>金額</th><th>オッズ</th><th>理由</th></tr>{body}</table></div><p class="muted">合計 {yen(s2.get("total_stake_yen"))}　オッズ取得 {e(s2.get("odds_observed_at") or "—")}　実際には購入しません</p>'
                    if bets else f'<p>見送り：{e(s2.get("skip_reason") or "")}</p>') + '</section>')
    if res and scored:
        h.append('<details class="sp"><summary>結果を見る</summary><p>3着内：' + e("・".join(map(str, res["finish_order"][:3]))) + f'　購入{yen(scored.get("stake_yen"))} → 払戻{yen(scored.get("payout_yen"))}</p></details>')
    if review:
        h.append('<details class="sp"><summary>Claudeの反省会を見る</summary>' + f'<p>{e(review.get("summary",""))}</p>'
                 + (f'<p>◎の結果：{e(review["honmei_result"])}</p>' if review.get("honmei_result") else "")
                 + (f'<p>失敗の分類：{e("、".join(review["failure_types"]))}</p>' if review.get("failure_types") else "")
                 + ("<p>学んだこと：</p><ul>" + "".join(f"<li>{e(x)}</li>" for x in review.get("lessons", [])) + "</ul>" if review.get("lessons") else "") + '</details>')
    h.append('<p class="actions"><a class="btn secondary" href="../results.html#claude">← 過去の成績へ戻る</a></p></main></body></html>\n')
    return "".join(h)


# ---- v2：全馬の採点一覧・重み・馬券妙味の解説（2026-12-20 ユーザー依頼。本番は承認後） ----
CSS2 = (".tbl.sc{font-size:13px}.tbl.sc th{white-space:nowrap;background:#fafafa}.tbl.sc td{white-space:nowrap}.wt{color:#71717a;font-size:11px;font-weight:400;display:block}"
        ".up{color:#0a7d32;font-weight:700}.dn{color:#b42318;font-weight:700}.on{font-weight:700}.val li{margin:0 0 10px}.tag{display:inline-block;border-radius:6px;padding:0 6px;font-size:12px;font-weight:700;margin-left:4px}"
        ".tag.y{background:#e7f6ec;color:#0a7d32}.tag.n{background:#f4f4f5;color:#52525b}.tag.o{background:#fdecec;color:#b42318}")
FLAG_LABELS = [  # (印, 理論の短い名前, 向き)。features.FLAGS と同じ順
    ("t0_handicap_drop", "ハンデ斤量減", "評価"), ("t1_against_bias", "双馬 馬場傾向に逆らう", "評価"), ("t1_cond_back", "双馬 条件好転", "評価"),
    ("t2_outside_loss", "メシ馬 外回しロス", "評価"), ("t3_lone_leader", "みねた 単騎逃げ", "消し*"), ("t3_contested_front", "みねた 先行争い", "消し"),
    ("t3_closer_fast_pace", "みねた 差し有利", "消し*"), ("t4_rebound", "今井 反動", "消し"), ("t4_heavy_schedule", "今井 連戦", "消し"),
    ("t4_fresh", "今井 休み明け", "評価"), ("t4_shorten", "今井 距離短縮", "評価"), ("t6_lap_match", "夏目 ラップ合う", "評価"),
    ("t6_lap_mismatch", "夏目 ラップ合わない", "消し"), ("t7_sire_cond_good", "亀谷 血統○", "評価"), ("t7_sire_cond_bad", "亀谷 血統×", "消し"),
    ("t9_speed_top_unpop", "西田 指数1位人気薄", "評価"), ("t9_speed_low", "西田 指数下位", "消し")]


def _x(v):
    return "—" if v is None else f"×{v:.3f}"


def _cls(v):
    return "up" if v is not None and v > 1.0005 else "dn" if v is not None and v < 0.9995 else ""


def _sel(b):
    return ("→" if b["type"] in ("馬単", "三連単") else "-").join(map(str, b["selection"]))


def load_factors(p):
    f = (p.get("step1_factors") or {}).get("file")
    if not f or not (ROOT / f).is_file():
        return None
    try:
        return json.loads((ROOT / f).read_text(encoding="utf-8"))
    except Exception:
        return None


def load_value(p, s2):
    if not s2 or not s2.get("odds_source") or not (ROOT / s2["odds_source"]).is_file():
        return None
    from claude_track.stake_opt import horse_value
    m = {int(h["no"]): float(h.get("win_prob") or 0) for h in p.get("horses", [])}
    t = sum(m.values()) or 1.0
    ent = json.loads((ROOT / s2["odds_source"]).read_text(encoding="utf-8"))["entries"]
    try:
        return horse_value({k: v / t for k, v in m.items()}, ent, s2.get("params") or {})
    except Exception:
        return None


def value_text(x, fx, v, bought, P):
    """1頭の馬券妙味の解説（数字から決まった文で作る。LLMは使わない）"""
    if not v:
        return "オッズが無いので妙味は計算できません。", ("n", "計算なし")
    parts = [f"Claudeの勝率 {pct(x.get('win_prob'))}（補正後）に対し、市場の勝率は {pct(v['market_win'])}（単勝 {v['win_odds'] or '—'}倍）。"]
    r = v["ratio"]
    parts.append(f"散らばりを市場とそろえると、Claudeの見立ては市場の {r:.2f}倍。")
    if fx:
        ups = [(n, m) for n, m in fx if m > 1.02]; dns = [(n, m) for n, m in fx if m < 0.98]
        if ups: parts.append("押し上げた材料：" + "・".join(f"{n}{_x(m)}" for n, m in ups) + "。")
        if dns: parts.append("押し下げた材料：" + "・".join(f"{n}{_x(m)}" for n, m in dns) + "。")
    parts.append(f"買い目の計算ではClaudeの見立てを{int(P['w']*100)}%・市場を{100-int(P['w']*100)}%の重みで混ぜるので、単勝の的中確率は {pct(v['win_p'])}、期待値は {v['win_ev']:+.2f}（＋なら控除を超える）。"
                 if v.get("win_ev") is not None else "単勝の期待値は計算できません。")
    if v.get("longshot_discount"):
        parts.append("単勝100倍以上なので、大穴の割引（×0.822）を掛けています。")
    b = v.get("best")
    if b and b["expected_value"] < 0.02:     # +0.02 未満は誤差の範囲として妙味に数えない
        b = None
    if b:
        stake = P["kelly"] * P["bankroll"] * b["expected_value"] / (b["market_odds"] - 1)
        parts.append(f"この馬を含む組番で最も期待値が高いのは {b['type']} {_sel(b)}（{b['market_odds']}倍・期待値 {b['expected_value']:+.2f}、プラスの組番は {v['positive_combos']}点）。"
                     + (f"1/4ケリーの計算では {stake:,.0f}円で100円に届かないため買いません。" if stake < 100 and not bought else ""))
    if bought:
        parts.append("実際の買い目：" + "、".join(f"{bb['type']} {_sel(bb)} {yen(bb['stake_yen'])}" for bb in bought) + "。")
        tag = ("y", "妙味あり・購入")
    elif b and v.get("win_ev") is not None and v["win_ev"] > 0:
        tag = ("y", "妙味あり（少額のため見送り）")
    elif b:
        tag = ("y", "組番で妙味あり")
    elif r >= 1.15:
        tag = ("n", "市場より上だが控除を超えない")
    elif r > 0.87:
        tag = ("n", "市場とほぼ同じ＝妙味なし")
    else:
        tag = ("o", "人気しすぎ＝妙味なし")
    return "".join(parts), tag


CSS3 = (  # 左の3列（馬番・馬名・単勝）と見出しの行を固定（スマホで横に動かしても馬名が見える。2026-12-20 ユーザー依頼）
    ".stkw{max-height:78vh;overflow:auto;-webkit-overflow-scrolling:touch}"
    ".tbl.stk{border-collapse:separate;border-spacing:0}.tbl.stk th,.tbl.stk td{border-bottom:1px solid #eee}"
    ".tbl.stk th{position:sticky;top:0;z-index:2;background:#fafafa}"
    ".tbl.stk td:nth-child(-n+3){position:sticky;z-index:1;background:#fff;box-sizing:border-box}"
    ".tbl.stk th:nth-child(-n+3){z-index:3;box-sizing:border-box;white-space:normal;overflow:hidden}"
    ".tbl.stk th:nth-child(1),.tbl.stk td:nth-child(1){left:0;width:30px;min-width:30px;max-width:30px;padding-left:2px;padding-right:4px}.tbl.stk th:nth-child(1){font-size:11px;white-space:nowrap}"
    ".tbl.stk th:nth-child(2),.tbl.stk td:nth-child(2){left:30px;width:92px;min-width:92px;max-width:92px;white-space:normal;font-size:12px;line-height:1.3;word-break:break-all}"
    ".tbl.stk th:nth-child(3),.tbl.stk td:nth-child(3){left:122px;width:50px;min-width:50px;max-width:50px;box-shadow:3px 0 4px -2px rgba(0,0,0,.18);border-right:1px solid #e4e4e7}")


def render_v2(p, s2, review, res, scored, sticky=False):
    base = render(p, s2, review, res, scored)
    fac = load_factors(p)
    fh = {int(x["no"]): x for x in (fac or {}).get("horses", [])}
    val = load_value(p, s2)
    vh = (val or {}).get("horses", {})
    P = {"w": (s2 or {}).get("w", 0.25), "kelly": 0.25, "bankroll": 60000, **((s2 or {}).get("params") or {})}
    hs = sorted(p.get("horses", []), key=lambda z: z["no"])
    # 補正前（Claudeの見立て）＝保存した勝率 ÷ mult_total を合計1に直したもの（逆算の目安）
    raw = {x["no"]: (x.get("win_prob") or 0) / (fh.get(x["no"], {}).get("mult_total") or 1.0) for x in hs}
    tr = sum(raw.values()) or 1.0
    has_th = any("theory_all_flags" in x for x in fh.values())
    adopted = {}
    if has_th:
        for x in fh.values():
            for f in x.get("theory_all_flags", []):
                adopted[f["flag"]] = f
    W = '<span class="wt">{}</span>'
    odds_th = "<th>単勝" + W.format("倍" if sticky else "STEP2で取得") + "</th>"
    head = ("<tr><th>馬番</th><th>馬名</th>" + (odds_th if sticky else "") + "<th>印</th><th>Claudeの見立て" + W.format("補正前の勝率（逆算）") + "</th>"
            "<th>調教師" + W.format("1標準偏差で×1.16・0.80〜1.25") + "</th><th>上がり順位" + W.format("1標準偏差で×1.33・0.65〜1.53") + "</th>"
            "<th>距離帯" + W.format("exp(0.7×差)・0.90〜1.11") + "</th><th>理論の総合" + W.format("印の倍率の積・0.85〜1.18") + "</th>"
            "<th>補正の合計" + W.format("4つの積") + "</th><th>STEP1勝率" + W.format("補正後・合計100%") + "</th>"
            + ("" if sticky else odds_th) + "<th>市場の勝率</th><th>自分÷市場" + W.format("散らばりをそろえた後") + "</th>"
            "<th>単勝期待値" + W.format(f"自分{int(P['w']*100)}%・市場{100-int(P['w']*100)}%") + "</th><th>妙味</th></tr>")
    body, notes, odds_by_no = [], [], {}
    tcls, wcls = ("tbl sc stk", "wrapx stkw") if sticky else ("tbl sc", "wrapx")
    for x in hs:
        f = fh.get(x["no"], {}); v = vh.get(x["no"]) or vh.get(str(x["no"]))
        bought = [b for b in (s2 or {}).get("bets", []) if x["no"] in b["selection"]]
        fx = [("調教師", f.get("mult_trainer")), ("上がり順位", f.get("mult_kick")), ("距離帯", f.get("mult_dist"))]
        fx += [(m["label"], m["mult"]) for m in f.get("theory_factor", [])]
        txt, tag = value_text(x, [(n, m) for n, m in fx if m is not None], v, bought, P)
        mt = f.get("mult_theory") if has_th else None
        rt = f"{v['ratio']:.2f}" if v else "—"
        ev = f"{v['win_ev']:+.2f}" if v and v.get("win_ev") is not None else "—"
        evc = _cls(1 + v["win_ev"]) if v and v.get("win_ev") is not None else ""
        oc = f'<td class="n">{e(v["win_odds"]) if v and v.get("win_odds") else "—"}</td>'
        odds_by_no[x["no"]] = oc
        body.append(f'<tr><td class="n">{e(x["no"])}</td><td>{e(x.get("name",""))}</td>' + (oc if sticky else "") + f'<td class="mk">{e(x.get("mark") or "")}</td>'
                    f'<td class="n">{pct(raw[x["no"]]/tr)}</td>'
                    + "".join(f'<td class="n {_cls(m)}">{_x(m)}</td>' for m in (f.get("mult_trainer"), f.get("mult_kick"), f.get("mult_dist"), mt, f.get("mult_total")))
                    + f'<td class="n"><b>{pct(x.get("win_prob"))}</b></td>' + ("" if sticky else oc)
                    + f'<td class="n">{pct(v["market_win"]) if v else "—"}</td><td class="n {_cls(v["ratio"]) if v else ""}">{rt}</td>'
                    f'<td class="n {evc}">{ev}</td>'
                    f'<td><span class="tag {tag[0]}">{e(tag[1])}</span></td></tr>')
        notes.append(f'<li><b>{e(x["no"])} {e(x.get("name",""))}</b> <span class="tag {tag[0]}">{e(tag[1])}</span><br>{e(txt)}</li>')
    sec = [f'<style>{CSS2}{CSS3 if sticky else ""}</style><section class="sheet"><p class="eyebrow dark">SCORE</p><h2>全馬の採点一覧</h2>'
           '<p class="muted">左から順に、Claudeの見立て（補正前）に各材料の倍率を掛け、合計を100%に直したものが STEP1 の勝率です。'
           '緑は上げた材料、赤は下げた材料。見出しの小さな字が、その材料の重み（どのくらい効かせているか）です。</p>'
           f'<div class="{wcls}"><table class="{tcls}">{head}{"".join(body)}</table></div>'
           + ('' if fac else '<p class="muted">このレースは補助データのファイルが無いため、補正の欄は空欄です。</p>')
           + ('' if has_th or not fac else ('<p class="muted">この日は補助データの作成で理論の印が計算できなかったため（倍率1.0。予想にも入っていません）、理論の欄は空欄です。</p>'
                                            if fac.get("theory_note") else '<p class="muted">このレースは理論の印の導入（2026-12-20）より前のため、理論の欄は空欄です。</p>'))
           + '</section>']
    if has_th:
        th = "".join(f'<th>{e(lab)}<span class="wt">{e(side)}・{"×%.3f" % adopted[k]["mult"] if adopted.get(k, {}).get("adopted") else "重み0（見送り）"}</span></th>' for k, lab, side in FLAG_LABELS)
        rows = []
        for x in hs:
            fl = {g["flag"]: g for g in fh.get(x["no"], {}).get("theory_all_flags", [])}
            rows.append(f'<tr><td class="n">{e(x["no"])}</td><td>{e(x.get("name",""))}</td>' + (odds_by_no.get(x["no"], "<td>—</td>") if sticky else "")
                        + "".join(f'<td class="{("on " + _cls(fl[k]["mult"])) if fl.get(k, {}).get("on") else "muted"}">{(_x(fl[k]["mult"]) if fl[k]["adopted"] else "○") if fl.get(k, {}).get("on") else "・"}</td>' for k, _, _ in FLAG_LABELS)
                        + f'<td class="n {_cls(fh.get(x["no"], {}).get("mult_theory"))}"><b>{_x(fh.get(x["no"], {}).get("mult_theory"))}</b></td><td class="muted">データなし</td><td class="muted">データなし</td></tr>')
        sec.append('<section class="sheet"><p class="eyebrow dark">THEORY</p><h2>予想家の理論ごとの評価</h2>'
                   '<p class="muted">当てはまった印に倍率（重み）を表示。「○」は当てはまったが、過去の検証で効かなかったため重み0（勝率に使っていない）。「・」は当てはまらない。*は理論とは逆向きに使っているもの（データでは逆に効いた）。根拠は theory_eval_v1/README.md。</p>'
                   f'<div class="{wcls}"><table class="{tcls}"><tr><th>馬番</th><th>馬名</th>{odds_th if sticky else ""}{th}<th>理論の総合</th><th>マジマジ 映像</th><th>井内 調教</th></tr>{"".join(rows)}</table></div></section>')
    sec.append('<section class="sheet"><p class="eyebrow dark">VALUE</p><h2>各馬の馬券妙味</h2>'
               + (f'<p class="muted">オッズ取得 {e((s2 or {}).get("odds_observed_at") or "—")}。妙味＝控除（約20〜25%）を超えて得になる見込みがあるか。数字は保存済みの STEP1 とそのときのオッズから、買い目と同じ計算をやり直したものです。</p>' if val else '<p class="muted">オッズが無いため、妙味は計算できません。</p>')
               + f'<ul class="val" style="padding-left:18px">{"".join(notes)}</ul></section>')
    marker = '<section class="sheet"><p class="eyebrow dark">ALL</p>'
    i = base.find(marker)
    return base[:i] + "".join(sec) + base[i:] if i >= 0 else base


LAB_BANNER = ('<div style="background:#fff7e6;border-bottom:1px solid #f5c06b;padding:8px 12px;font-size:13px;font-weight:700">'
              'LAB 試作：予想結果ページの新しい表示（全馬の採点一覧・理論ごとの評価・馬券妙味）。本番には未反映です。</div>')


def lab_page(html):
    """docs/lab/claude-reports-v2/ に置く試作版：2階層下からのリンク・検索よけ・試作の帯"""
    html = html.replace('href="../assets/', 'href="../../assets/').replace('href="../results.html', 'href="../../results.html')
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta name="robots" content="noindex,nofollow">', 1)
    return html.replace("<body>", "<body>" + LAB_BANNER, 1)


def main(pred_dir: Path | None = None, out_dir: Path | None = None, results_dir: Path | None = None, layout: str = "v1", only: list | None = None, lab: bool = False):
    pred_dir = pred_dir or ROOT / "claude_track/predictions"
    out_dir = out_dir or ROOT / "docs/claude-reports"
    results_dir = results_dir or ROOT / "e2e_validation/results"
    scored = {x["race_id"]: x for x in sc.run(pred_dir, results_dir)["races"]}
    n = 0
    for rid, slot in sc.load_race_files(pred_dir).items():
        p = slot["step1"]
        if not p or (only and rid not in only):
            continue
        rf = sc.resolve_result(rid, results_dir)
        res = json.loads(rf.read_text(encoding="utf-8")) if rf else None
        rv = ROOT / "claude_track/reviews" / f"{rid}.json"
        review = json.loads(rv.read_text(encoding="utf-8")) if rv.is_file() else None
        out_dir.mkdir(parents=True, exist_ok=True)
        if layout == "v2s":
            html = render_v2(p, slot["step2"], review, res, scored.get(rid), sticky=True)
        else:
            html = (render_v2 if layout == "v2" else render)(p, slot["step2"], review, res, scored.get(rid))
        if lab:
            html = lab_page(html)
        (out_dir / f"{rid}.html").write_text(html, encoding="utf-8")
        n += 1
    print(f"wrote {n} reports")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", choices=["v1", "v2", "v2s"], default="v2s")
    ap.add_argument("--out-dir")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--lab", action="store_true", help="LAB の試作として出力（docs/lab/claude-reports-v2/ 用）")
    ap.add_argument("--since", help="この日付以降のレースだけ（例 2026-12-19）")
    a = ap.parse_args()
    only = a.only
    if a.since:
        only = [rid for rid in sc.load_race_files(ROOT / "claude_track/predictions") if rid[:10] >= a.since]
    main(out_dir=Path(a.out_dir) if a.out_dir else None, layout=a.layout, only=only, lab=a.lab)
