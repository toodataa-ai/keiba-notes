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


MONTH_HTML = """<table id="schedule"><tbody>
<tr><td class="hr-tableSchedule__data--date" rowspan="2"> 12日（土） <p><a href="/keiba/race/list/26060503">5回中山3日</a></p></td>
<td><a href="/keiba/race/index/2606050311">ターコイズS</a></td></tr>
<tr><td class="hr-tableSchedule__data--date"> 12日（土） <p><a href="/keiba/race/list/26090503">5回阪神3日</a></p></td></tr>
<tr><td class="hr-tableSchedule__data--date"> 13日（日） <p><a href="/keiba/race/list/26060504">5回中山4日</a></p></td></tr>
<tr><td class="hr-tableSchedule__data--date"> 26日（土） <p><a href="/keiba/race/list/26060507">5回中山7日</a></p></td></tr>
<tr><td> 12日 <a href="/keiba/race/list/26420501">地方（対象外）</a></td></tr>
</tbody></table>"""


def day_html(day, n=12):
    return "".join(f'<a href="/keiba/race/index/{day}{r:02d}">{r}R</a>' for r in range(1, n + 1)) + '<a href="/keiba/race/index/2605050711">他の日</a>'


class TestSchedule(unittest.TestCase):
    def test_parse_monthly(self):
        from sire_db_v1 import schedule as s
        got = s.parse_monthly(BeautifulSoup(MONTH_HTML, "html.parser"), 2026, 12)
        self.assertEqual(got, [("2026-12-12", "26060503"), ("2026-12-12", "26090503"), ("2026-12-13", "26060504"), ("2026-12-26", "26060507")])

    def test_parse_daylist(self):
        from sire_db_v1 import schedule as s
        got = s.parse_daylist(BeautifulSoup(day_html("26060503"), "html.parser"), "26060503")
        self.assertEqual(len(got), 12); self.assertEqual(got[10], "2606050311")

    def test_sportnavi_codes_past_days_only_and_cached(self):
        import tempfile
        from pathlib import Path
        from sire_db_v1 import schedule as s
        calls = []

        def get(u):
            calls.append(u)
            if "monthly" in u:
                return BeautifulSoup(MONTH_HTML if "month=12" in u else "<p></p>", "html.parser")
            return BeautifulSoup(day_html(u.rsplit("/", 1)[1]), "html.parser")
        with tempfile.TemporaryDirectory() as d:
            cp = Path(d) / "c.json"
            got = s.sportnavi_codes(get, cp, "2026-11", today="2026-12-16")
            self.assertEqual(len(got), 36)                                 # 12/12 の2場＋12/13 の1場、各12R（12/26 はまだ）
            self.assertIn(("2026-12-13", "2606050411"), got)
            self.assertFalse(any(c.startswith("26060507") for _, c in got))
            n_day = sum(1 for u in calls if "/race/list/" in u)
            self.assertEqual(n_day, 3)
            calls.clear()
            got2 = s.sportnavi_codes(get, cp, "2026-11", today="2026-12-16")
            self.assertEqual(set(got2), set(got))
            self.assertEqual(sum(1 for u in calls if "/race/list/" in u), 0)   # 2回目は控えを使い、日のページは読まない

    def test_race_codes_union_with_labels(self):
        import tempfile
        from pathlib import Path
        from sire_db_v1 import schedule as s
        get = lambda u: BeautifulSoup(MONTH_HTML if "month=12" in u else (day_html(u.rsplit("/", 1)[1]) if "/race/list/" in u else "<p></p>"), "html.parser")
        with tempfile.TemporaryDirectory() as d:
            got = s.race_codes(["2026"], get, Path(d) / "c.json", today="2026-12-16")
            lab = s.race_codes(["2026"])
            self.assertTrue(set(lab) <= set(got))
            self.assertIn(("2026-12-12", "2609050311"), got)
            self.assertEqual(got, sorted(set(got), reverse=True))


if __name__ == "__main__":
    unittest.main()
