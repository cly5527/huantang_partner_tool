from app.repository import find_race_supplement_target, load_catalog


def test_yellow_young_bird_is_feather_race():
    catalog = load_catalog()
    rows = [row for row in catalog["partners"] if row.get("name") == "黄色幼鸟"]
    assert rows
    assert all(row.get("race") == "羽" for row in rows)


def test_find_unique_blank_race_target():
    catalog = {"partners": [{"name": "测试伙伴", "race": "", "source": "builtin"}]}
    target = find_race_supplement_target(catalog, "测试伙伴", "雷")
    assert target and target["name"] == "测试伙伴"


def test_existing_race_or_ambiguous_blank_is_not_overwritten():
    existing = {"partners": [{"name": "测试伙伴", "race": "雷", "source": "builtin"}]}
    assert find_race_supplement_target(existing, "测试伙伴", "雷") is None
    ambiguous = {"partners": [
        {"name": "测试伙伴", "race": "", "source": "builtin"},
        {"name": "测试伙伴", "race": "", "source": "builtin"},
    ]}
    assert find_race_supplement_target(ambiguous, "测试伙伴", "雷") is None
