"""가전무쌍 DB(DATABASE_URL)에서 상품 목록을 읽어 data/export.csv로 내보낸다 — 읽기만 한다.

가전무쌍 DB에는 products 테이블이 따로 없어서 가격 기록 테이블에서 상품마다 가장 최근 기록 한 줄을 고른다.
  id          product_price_history.id (그 상품의 가장 최근 기록 번호)
  model_name  model_number (비어 있으면 product_name)
  brand       product_meta.brand
              → 없으면 search_store 검색 결과에서 id가 product_key와 같은 항목의 brand
              → 없으면 search_store에서 title이 product_name과 똑같은 항목의 brand (브랜드가 하나로 정해질 때만)
  category    product_meta.category → product_signal_state.category → price_alert.category
              (search_store의 검색어 · 에누리 분류는 카테고리 체계가 달라 쓰지 않는다)
  price       그 기록의 최저가 (min_price)
  source      그 기록에서 가장 싼 판매처 (mall_data 첫 칸)
              DB에는 실제 판매처 정보가 없고 mall_data도 일부 기록에만 있어 대부분 비어 있다
  updated_at  그 기록이 저장된 시각 (created_at · 한국 시간)

실행 (가전무쌍 백엔드 가상환경의 파이썬 — asyncpg가 들어 있다)
  ~/Developer/appliance_trend_insight-main/.venv/bin/python export_from_gajeon.py
  # 다른 .env를 쓰려면 --env 경로
"""
import argparse
import asyncio
import csv
from datetime import timedelta, timezone
from pathlib import Path

import asyncpg

HERE = Path(__file__).resolve().parent
DEFAULT_ENV = Path.home() / "Developer/appliance_trend_insight-main/backend/.env"
DEFAULT_OUT = HERE / "data/export.csv"
COLUMNS = ["id", "model_name", "brand", "category", "price", "source", "updated_at"]
KST = timezone(timedelta(hours=9))

SQL = r"""
WITH latest AS (
    SELECT DISTINCT ON (product_key)
           id, product_key, product_name, model_number, min_price, mall_data, created_at
    FROM product_price_history
    WHERE min_price > 0
    ORDER BY product_key, snapshot_date DESC, snapshot_hour DESC, id DESC
),
ss AS (   -- 검색 결과 캐시(items는 JSON 배열 텍스트)를 상품 단위로 편다
    SELECT e->>'id' AS pid, e->>'title' AS title, NULLIF(TRIM(e->>'brand'), '') AS brand
    FROM search_store s,
         jsonb_array_elements(CASE WHEN s.items ~ '^\s*\[' THEN s.items::jsonb ELSE '[]'::jsonb END) e
),
ss_by_id AS (
    SELECT pid, MIN(brand) AS brand FROM ss WHERE brand IS NOT NULL GROUP BY pid
),
ss_by_title AS (   -- 같은 제목에 브랜드가 둘 이상이면 쓰지 않는다
    SELECT title, MIN(brand) AS brand FROM ss WHERE brand IS NOT NULL
    GROUP BY title HAVING COUNT(DISTINCT brand) = 1
),
alert_cat AS (
    SELECT product_key, MIN(category) AS category FROM price_alert
    WHERE COALESCE(category, '') <> '' GROUP BY product_key
)
SELECT l.id,
       COALESCE(NULLIF(TRIM(l.model_number), ''), l.product_name) AS model_name,
       COALESCE(NULLIF(TRIM(m.brand), ''), bi.brand, bt.brand) AS brand,
       COALESCE(NULLIF(TRIM(m.category), ''), NULLIF(TRIM(sig.category), ''), ac.category) AS category,
       l.min_price AS price,
       CASE WHEN jsonb_typeof(l.mall_data::jsonb) = 'array'
            THEN l.mall_data::jsonb -> 0 ->> 'mall' END AS source,
       l.created_at AS updated_at
FROM latest l
LEFT JOIN product_meta m           ON m.product_key = l.product_key
LEFT JOIN ss_by_id bi              ON bi.pid = l.product_key
LEFT JOIN ss_by_title bt           ON bt.title = l.product_name
LEFT JOIN product_signal_state sig ON sig.product_key = l.product_key
LEFT JOIN alert_cat ac             ON ac.product_key = l.product_key
ORDER BY l.id
"""


def read_database_url(env_path: Path) -> str:
    """.env에서 DATABASE_URL 한 줄만 읽는다 (값은 화면에 찍지 않는다)."""
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{env_path}에 DATABASE_URL이 없습니다")


async def export(url: str, out: Path) -> int:
    conn = await asyncpg.connect(url, statement_cache_size=0, timeout=20)
    try:
        # 읽기 전용 트랜잭션 — 이 안에서는 INSERT · UPDATE · DELETE가 DB에서 막힌다
        async with conn.transaction(readonly=True):
            rows = await conn.fetch(SQL)
    finally:
        await conn.close()

    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:   # 엑셀에서 한글이 깨지지 않게
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for r in rows:
            ts = r["updated_at"]
            w.writerow([
                r["id"], r["model_name"] or "", r["brand"] or "", r["category"] or "",
                r["price"], r["source"] or "",
                ts.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S") if ts else "",
            ])
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env", default=str(DEFAULT_ENV), help="DATABASE_URL이 든 .env 경로")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="내보낼 CSV 경로")
    args = ap.parse_args()
    n = asyncio.run(export(read_database_url(Path(args.env).expanduser()), Path(args.out).expanduser()))
    print(f"{n}개 상품을 {args.out}로 내보냈습니다")


if __name__ == "__main__":
    main()
