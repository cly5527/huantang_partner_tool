from app.repository import load_catalog


def rows_by_id(catalog, partner_id):
    return [row for row in catalog["partners"] if row.get("id") == partner_id]


def one_by_name(catalog, name):
    rows = [row for row in catalog["partners"] if row.get("name") == name]
    assert len(rows) == 1
    return rows[0]


def test_user_catalog_corrections_by_id_and_name():
    catalog = load_catalog()
    for partner_id, race in {9: "火", 14: "妖", 7: "水", 5: "妖", 100: "人", 99: "仙", 63: "羽", 64: "仙", 105: "雷", 102: "雷", 107: "仙", 108: "人", 109: "水", 113: "雷", 114: "雷", 115: "妖", 116: "妖", 117: "地", 118: "地", 119: "火", 120: "火", 124: "火", 127: "水", 129: "妖", 131: "魔", 133: "灵", 135: "羽", 137: "雷", 140: "妖", 141: "火", 144: "魔", 205: "人", 206: "地", 207: "仙"}.items():
        rows = rows_by_id(catalog, partner_id)
        assert rows
        assert all(row.get("race") == race for row in rows)

    assert one_by_name(catalog, "水生蜥")["id"] == 37
    assert one_by_name(catalog, "琉璃蝎")["id"] == 56
    assert one_by_name(catalog, "大祭司")["race"] == "人"
    assert one_by_name(catalog, "闪电")["race"] == "雷"
    assert one_by_name(catalog, "天妖狐")["race"] == "灵"
    assert one_by_name(catalog, "百战虎魄")["race"] == "魔"
    assert one_by_name(catalog, "小冥火")["race"] == "火"
    assert one_by_name(catalog, "金角仙童")["race"] == "仙"
    assert one_by_name(catalog, "金角蟒")["race"] == "水"
    assert one_by_name(catalog, "金甲猪")["race"] == "地"
    assert one_by_name(catalog, "金色硬甲蝎")["race"] == "魔"
    assert one_by_name(catalog, "玄黄鸟")["race"] == "羽"
    assert one_by_name(catalog, "冥虎王")["race"] == "灵"
    assert one_by_name(catalog, "玄色帝火")["race"] == "仙"
