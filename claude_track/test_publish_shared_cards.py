import json, tempfile, unittest
from pathlib import Path

from claude_track.publish_shared_cards import publish


def card(race_no=11, **extra):
    return {"price_blind": True, "date": "2026-11-29", "venue": "東京", "race_no": race_no,
            "horses": [{"name": "A", "past": [{"excerpt": "3 番人気"}]}], **extra}


class PublishSharedCards(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.inp, self.out = Path(t.name) / "in", Path(t.name) / "out"

    def put(self, rid, name, doc):
        d = self.inp / rid; d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def test_latest_snapshot_and_names(self):
        self.put("2026-11-29-05-11", "20261128T000000Z.json", card(v=1))
        self.put("2026-11-29-05-11", "20261129T000000Z.json", card(v=2))
        self.put("2026-11-29-05-12", "20261129T000000Z.json", card(12))
        publish(["2026-11-29"], self.inp, self.out)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["2026-11-29_東京.json", "2026-11-29_東京_12R.json"])
        self.assertEqual(json.loads((self.out / "2026-11-29_東京.json").read_text(encoding="utf-8"))["v"], 2)
        self.assertEqual(publish(["2026-11-29"], self.inp, self.out), [])

    def test_refuses_prices(self):
        for bad in (card(price_blind=False), card(win_odds=2.1), card(going_cells=["1番人気"])):
            self.put("2026-11-29-05-11", "20261129T000000Z.json", bad)
            with self.assertRaises(ValueError):
                publish(["2026-11-29"], self.inp, self.out)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
