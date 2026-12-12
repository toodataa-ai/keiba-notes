import unittest
import going_sportnavi as g

HTML = '<html><body><p>2026年12月12日（土） 5回中山3日 10:05発走 3歳以上1勝クラス 芝・右 1800m 天気： 曇 馬場： 稍重 3歳以上</p></body></html>'


class T(unittest.TestCase):
    def test_header(self):
        self.assertEqual(g.parse_header(HTML), ('2026-12-12', '芝', '曇', '稍重'))

    def test_no_header(self):
        self.assertIsNone(g.parse_header('<html><body>x</body></html>'))


if __name__ == '__main__':
    unittest.main()
