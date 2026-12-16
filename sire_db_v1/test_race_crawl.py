import unittest

from bs4 import BeautifulSoup

from sire_db_v1 import race_crawl as rc

HTML = """<html><head><title>テストレース 結果</title><script>var x=1;</script></head><body>
<h1>テストレース</h1><p>天気：晴 馬場：良</p>
<table><tr><th>着順</th><th>馬名</th><th>騎手</th></tr>
<tr><td>1</td><td><a href="/keiba/directory/horse/2020100001/">アルファ</a></td><td><a href="/keiba/directory/jockey/01234/">甲 乙</a></td></tr></table>
<table><tr><td>ラップ</td><td>12.3 - 11.0</td></tr></table></body></html>"""


class T(unittest.TestCase):
    def test_dump_keeps_everything(self):
        d = rc.dump_page(BeautifulSoup(HTML, "html.parser"), "http://x/y")
        self.assertEqual(len(d["tables"]), 2)
        self.assertEqual(d["tables"][0][0], ["着順", "馬名", "騎手"])
        self.assertEqual(d["tables"][0][1][1], "アルファ⟨/keiba/directory/horse/2020100001/⟩")
        self.assertEqual(d["tables"][0][1][2], "甲 乙⟨/keiba/directory/jockey/01234/⟩")
        self.assertIn("馬場： 良", d["text"].replace("：良", "： 良"))
        self.assertNotIn("var x", d["text"])
        self.assertEqual(d["tables"][1][0], ["ラップ", "12.3 - 11.0"])
        self.assertEqual(d["title"], "テストレース 結果")

    def test_codes_newest_first(self):
        c = rc.race_codes(["2026", "2025"])
        self.assertTrue(c and c[0][0] >= c[-1][0])
        self.assertEqual(len(c[0][1]), 10)

    # ---- 未完成ページ（人気が「-」・通過順位が空）を取得済みにしない ----
    HEAD = ["着順", "枠番", "馬番", "馬名", "タイム", "通過順位 上がり3Fタイム", "騎手名", "人気 （オッズ）", "調教師"]

    def pages(self, pops):
        rows = [[str(i + 1), "1", str(i + 1), "馬", "1:32.7", "13-12 34.0", "騎手", p, "調教師"] for i, p in enumerate(pops)]
        rows.append(["取消", "8", "9", "馬", "", "", "騎手", "-", "調教師"])     # 取消の馬の「-」は数えない
        return {"result": {"tables": [[self.HEAD] + rows]}}

    def test_complete_page(self):
        self.assertTrue(rc.is_complete(self.pages(["4 (6.2)", "14 (91.3)"])))

    def test_incomplete_page(self):
        self.assertFalse(rc.is_complete(self.pages(["- (6.2)", "- (91.3)"])))
        self.assertFalse(rc.is_complete(self.pages(["4 (6.2)", "- (91.3)"])))
        self.assertFalse(rc.is_complete({"result": {"tables": []}}))

    def test_drop_incomplete(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "race_pages").mkdir()
            recs = [{"code": "A", "pages": self.pages(["1 (2.0)"])}, {"code": "B", "pages": self.pages(["- (2.0)"])},
                    {"code": "C", "pages": self.pages(["- (2.0)"]), "incomplete": True}]
            (d / "race_pages" / "2026.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
            (d / "race_pages_done.txt").write_text("A\nB\nC\n")
            self.assertEqual(rc.drop_incomplete(d), ["B"])
            left = [json.loads(x)["code"] for x in (d / "race_pages" / "2026.jsonl").read_text().splitlines()]
            self.assertEqual(left, ["A", "C"])
            self.assertEqual((d / "race_pages_done.txt").read_text().split(), ["A", "C"])
            self.assertEqual(rc.drop_incomplete(d), [])


if __name__ == "__main__":
    unittest.main()
