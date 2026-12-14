import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from product_check import checks, db  # noqa: E402


@pytest.fixture(scope="module")
def dbfile(tmp_path_factory):
    p = tmp_path_factory.mktemp("d") / "t.db"
    subprocess.run([sys.executable, str(ROOT / "load_data.py"), str(ROOT / "data/sample_products.csv"),
                    "--db", str(p)], check=True, cwd=ROOT)
    return p


def test_read_only_blocks_write(dbfile):
    for bad in ["DELETE FROM products", "select 1; drop table products", "UPDATE products SET price=0"]:
        with pytest.raises(ValueError):
            db.run_select(bad, dbfile)


def test_select_works(dbfile):
    r = db.run_select("SELECT count(*) AS n FROM products;", dbfile)
    assert r["rows"][0]["n"] == 13


def test_missing(dbfile):
    ids = {r["id"] for r in checks.find_missing(path=dbfile)}
    assert ids == {8, 10}


def test_outliers(dbfile):
    found = {r["id"]: r["reason"] for r in checks.find_price_outliers(path=dbfile)}
    assert found[5] == "너무 높음" and found[4] == "너무 낮음" and found[13] == "너무 낮음"
    assert 1 not in found


def test_accessory(dbfile):
    found = {r["id"]: r["판정"] for r in checks.find_accessory_suspects(path=dbfile)}
    assert found == {4: "부속품 의심", 13: "부속품 의심"}


def test_duplicates(dbfile):
    d = checks.find_duplicates(path=dbfile)
    assert len(d) == 1 and set(d[0]["ids"]) == {6, 9}


def test_accessory_exceptions(tmp_path):
    import sqlite3
    p = tmp_path / "a.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE products (id INTEGER, model_name TEXT, brand TEXT, category TEXT, price REAL, source TEXT, updated_at TEXT)")
    c.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?)", [
        (1, "리모컨 기능 선풍기", "A", "선풍기", 50000, "x", ""),
        (2, "필터 내장형 식기세척기", "B", "식기세척기", 700000, "x", ""),
        (3, "선풍기 리모컨 호환", "C", "선풍기", 9000, "x", ""),
    ])
    c.commit(); c.close()
    found = {r["id"]: r["판정"] for r in checks.find_accessory_suspects(path=p)}
    assert found == {3: "확인 필요 (비교할 카테고리 가격 없음)"}  # 선풍기가 2개뿐이라 가격 비교 불가


def test_accessory_needs_low_price(tmp_path):
    import sqlite3
    p = tmp_path / "c.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE products (id INTEGER, model_name TEXT, brand TEXT, category TEXT, price REAL, source TEXT, updated_at TEXT)")
    c.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?)", [
        (1, "리모컨 선풍기 스탠드", "A", "선풍기", 89000, "x", ""),
        (2, "BLDC 선풍기", "B", "선풍기", 120000, "x", ""),
        (3, "타워형 선풍기", "C", "선풍기", 99000, "x", ""),
        (4, "선풍기 리모컨 호환", "D", "선풍기", 9000, "x", ""),
        (5, "청소기 필터 호환", "E", "", 5000, "x", ""),
    ])
    c.commit(); c.close()
    found = {r["id"]: r for r in checks.find_accessory_suspects(path=p)}
    assert 1 not in found  # 본품 가격이면 부속품 단어가 있어도 걸리지 않음
    assert found[4]["판정"] == "부속품 의심" and found[4]["category_median"] == 94000
    assert found[5]["판정"] == "확인 필요 (비교할 카테고리 가격 없음)"
    assert set(found) == {4, 5}


def test_outliers_skip_blank_category(tmp_path):
    import sqlite3
    p = tmp_path / "b.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE products (id INTEGER, model_name TEXT, brand TEXT, category TEXT, price REAL, source TEXT, updated_at TEXT)")
    c.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?)",
                  [(i, f"m{i}", "b", "", pr, "", "") for i, pr in enumerate([10000, 500000, 2000000, 30000], 1)])
    c.commit(); c.close()
    assert checks.find_price_outliers(path=p) == []


def test_run_all(dbfile, tmp_path):
    r = checks.run_all(save=True, path=dbfile, out_dir=tmp_path)
    assert r["빈칸_현황"]["total"] == 13 and r["필수항목_누락"]["count"] == 2
    assert Path(r["중복_등록"]["report"]).exists()


def test_report(tmp_path):
    p = checks.save_report("가격 이상치", [{"id": 1, "missing": ["price"]}], tmp_path)
    assert Path(p).read_text(encoding="utf-8-sig").startswith("id,missing")


def test_server_lists_tools():
    from product_check.server import server
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"run_sql", "find_missing", "find_price_outliers", "save_report", "run_all_checks", "missing_summary"} <= names
