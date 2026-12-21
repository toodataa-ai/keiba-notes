"""HANDOFF.md（非公開リポジトリ research/jra-win-roi/）の「# Claude の研究（combo_screen_v1）」の見出しの下に、
事前記録の途中経過を書く。Claude の区切り（<!-- combo_live:start --> 〜 <!-- combo_live:end -->）の中だけを毎週差し替える。
  python3 -m combo_screen_v1.live.handoff --handoff <HANDOFF.md> --md <summarize.py --md の出力>
- 区切りが無ければ、Claude の見出しの節の終わり（次の「# 」の見出しの前、無ければファイルの終わり）に作る。
- Claude の見出しが無ければ何もしない（終了コード1）。
- 書いたあと、区切りの中を除いた部分が元と1文字も変わっていないことを確かめ、違えば書かない（終了コード1）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HEAD = "# Claude の研究（combo_screen_v1）"
START = "<!-- combo_live:start -->"
END = "<!-- combo_live:end -->"


def strip_block(t: str) -> str:
    return re.sub(re.escape(START) + r".*?" + re.escape(END) + r"\n?", "", t, flags=re.S)


def update(text: str, md: str) -> str | None:
    block = f"{START}\n{md.rstrip()}\n{END}\n"
    if START in text and END in text:
        new = re.sub(re.escape(START) + r".*?" + re.escape(END) + r"\n?", lambda _m: block, text, count=1, flags=re.S)
    else:
        i = text.find(HEAD)
        if i < 0:
            return None
        m = re.compile(r"^# ", re.M).search(text, i + len(HEAD))
        j = m.start() if m else len(text)
        pre = text[:j]
        if not pre.endswith("\n"):
            pre += "\n"
        new = pre + "\n" + block + ("\n" if m else "") + text[j:]
        # 足したのは区切りの前後の空行だけ
        if strip_block(new).replace("\n", "") != text.replace("\n", ""):
            return None
        return new
    if strip_block(new) != strip_block(text):
        return None
    return new


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--handoff", required=True)
    ap.add_argument("--md", required=True)
    a = ap.parse_args(argv)
    p = Path(a.handoff)
    text = p.read_text(encoding="utf-8")
    new = update(text, Path(a.md).read_text(encoding="utf-8"))
    if new is None:
        print("::warning::HANDOFF.md を更新できない（Claude の見出しが無いか、ほかの部分が変わる）")
        return 1
    if new == text:
        print("変更なし"); return 0
    p.write_text(new, encoding="utf-8")
    print("HANDOFF.md の Claude の区切りを更新")
    return 0


if __name__ == "__main__":
    sys.exit(main())
