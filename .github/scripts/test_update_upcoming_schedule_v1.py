import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("u", pathlib.Path(__file__).with_name("update_upcoming_schedule_v1.py"))
u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)


def test_head_before_card():
    t = "2027年1月4日（月） 1回中山1日 - 発走 日刊スポーツ賞中山金杯 GIII 芝・右 2000m 天気：-"
    assert u.parse_head(t) == {"track": "中山", "race": "日刊スポーツ賞中山金杯（GⅢ）", "post_time": ""}


def test_head_with_time_and_no_grade():
    t = "2026年12月27日（日） 5回阪神8日 15:15発走 ギャラクシーステークス ダート・右 1400m"
    assert u.parse_head(t) == {"track": "阪神", "race": "ギャラクシーステークス", "post_time": "15:15"}


def test_head_g1():
    t = "2026年12月27日（日） 5回中山8日 15:40 発走 有馬記念 GI 芝・右 2500m"
    assert u.parse_head(t)["race"] == "有馬記念（GⅠ）" and u.parse_head(t)["post_time"] == "15:40"
