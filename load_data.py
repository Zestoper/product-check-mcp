"""CSV를 SQLite products 테이블로 적재한다

사용 예
  python load_data.py data/products.csv
  python load_data.py export.csv --map model_name=name --map price=lowest_price
"""
import argparse
import csv
import sqlite3
from pathlib import Path

from product_check.db import DEFAULT_DB

COLUMNS = ["id", "model_name", "brand", "category", "price", "source", "updated_at"]


def to_price(v: str):
    v = (v or "").replace(",", "").replace("원", "").strip()
    try:
        return float(v) if v else None
    except ValueError:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_path")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--map", action="append", default=[],
                    help="우리 컬럼=CSV 컬럼 (예: model_name=name)")
    args = ap.parse_args()
    mapping = {c: c for c in COLUMNS}
    for m in args.map:
        k, v = m.split("=", 1)
        mapping[k] = v

    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.db)
    conn.execute("DROP TABLE IF EXISTS products")
    conn.execute("""CREATE TABLE products (
        id INTEGER PRIMARY KEY, model_name TEXT, brand TEXT, category TEXT,
        price REAL, source TEXT, updated_at TEXT)""")
    n = 0
    with open(args.csv_path, encoding="utf-8-sig") as f:
        for i, row in enumerate(csv.DictReader(f), start=1):
            rec = {c: row.get(mapping[c]) for c in COLUMNS}
            rec["id"] = int(rec["id"]) if (rec["id"] or "").isdigit() else i
            rec["price"] = to_price(rec["price"])
            conn.execute(f"INSERT INTO products VALUES ({','.join('?' * len(COLUMNS))})",
                         [rec[c] for c in COLUMNS])
            n += 1
    conn.commit()
    conn.close()
    print(f"{n}개 상품을 {args.db}에 적재했습니다")


if __name__ == "__main__":
    main()
