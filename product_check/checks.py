"""상품 데이터 검수 규칙"""
import csv
import re
from datetime import datetime
from pathlib import Path
from statistics import median

from .db import connect_ro

REQUIRED_FIELDS = ["model_name", "brand", "category", "price"]
# 본품 대신 부속품이 섞여 들어올 때 자주 보이는 단어
ACCESSORY_WORDS = ["필터", "리모컨", "호환", "거치대", "커버", "부품", "소모품", "브러시", "더스트백", "케이블"]
# 본품 설명에 들어가는 표현은 부속품으로 보지 않음 (예: 리모컨 기능 선풍기 · 필터 내장형 식기세척기)
ACCESSORY_EXCEPT = re.compile(r"(리모컨|필터|브러시|케이블)\s*(기능|내장|포함|일체|겸용|제어|조작|탑재)")
NO_VALUE = "(값 없음)"
REPORT_DIR = Path(__file__).resolve().parent.parent / "reports"


def _rows(sql: str, params=(), path=None) -> list[dict]:
    with connect_ro(path) as conn:
        return [dict(r) for r in conn.execute(sql, params)]


def find_missing(fields: list[str] | None = None, path=None) -> list[dict]:
    """필수 항목이 비어 있거나 가격이 0 이하인 상품"""
    fields = fields or REQUIRED_FIELDS
    bad = []
    for row in _rows("SELECT * FROM products", path=path):
        missing = [f for f in fields if row.get(f) in (None, "") or (f == "price" and (row.get(f) or 0) <= 0)]
        if missing:
            bad.append({"id": row["id"], "model_name": row.get("model_name"), "missing": missing})
    return bad


def missing_summary(path=None) -> dict:
    """항목별 빈칸 수 (데이터 자체가 비었는지 먼저 확인하는 용도)"""
    rows = _rows("SELECT * FROM products", path=path)
    out = {"total": len(rows)}
    for f in REQUIRED_FIELDS + ["source"]:
        out[f] = sum(1 for r in rows if r.get(f) in (None, "") or (f == "price" and (r.get(f) or 0) <= 0))
    return out


def find_price_outliers(category: str | None = None, low: float = 0.5, high: float = 2.0, path=None) -> list[dict]:
    """같은 카테고리 중앙값 대비 low배 미만 또는 high배 초과인 가격"""
    # 카테고리가 빈 상품은 서로 다른 품목이 섞이므로 비교에서 뺀다
    sql = "SELECT id, model_name, brand, category, price FROM products WHERE price > 0 AND category IS NOT NULL AND category <> ''"
    params: tuple = ()
    if category:
        sql += " AND category = ?"
        params = (category,)
    rows = _rows(sql, params, path)
    by_cat: dict[str, list[float]] = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r["price"])
    out = []
    for r in rows:
        prices = by_cat[r["category"]]
        if len(prices) < 3:  # 비교 대상이 너무 적으면 판단하지 않음
            continue
        med = median(prices)
        ratio = r["price"] / med
        if ratio < low or ratio > high:
            out.append({**r, "category_median": med, "ratio": round(ratio, 2),
                        "reason": "너무 낮음" if ratio < low else "너무 높음"})
    return out


def find_accessory_suspects(max_ratio: float = 0.3, path=None) -> list[dict]:
    """부속품 단어가 있고 가격도 같은 카테고리 중앙값의 max_ratio배 미만인 상품

    단어만 보면 "리모컨 선풍기 스탠드" 같은 본품도 걸리므로 가격 조건을 함께 본다.
    카테고리가 비었거나 같은 카테고리 상품이 3개 미만이면 비교할 수 없어 "확인 필요"로 따로 표시한다.
    """
    pattern = re.compile("|".join(ACCESSORY_WORDS))
    rows = _rows("SELECT id, model_name, brand, category, price FROM products", path=path)
    by_cat: dict[str, list[float]] = {}
    for r in rows:
        if r["category"] and (r["price"] or 0) > 0:
            by_cat.setdefault(r["category"], []).append(r["price"])
    out = []
    for r in rows:
        name = r["model_name"] or ""
        cleaned = ACCESSORY_EXCEPT.sub("", name)
        hits = pattern.findall(cleaned)
        if not hits:
            continue
        prices = by_cat.get(r["category"] or "", [])
        med = median(prices) if len(prices) >= 3 else None
        if med is None:
            verdict = "확인 필요 (비교할 카테고리 가격 없음)"
        elif (r["price"] or 0) <= 0:
            verdict = "확인 필요 (가격 없음)"
        elif r["price"] < med * max_ratio:
            verdict = "부속품 의심"
        else:
            continue  # 본품 수준 가격이면 부속품 단어가 있어도 본품으로 본다
        out.append({**r, "matched": hits, "category_median": med, "판정": verdict})
    return out


def find_duplicates(path=None) -> list[dict]:
    """같은 판매처에 공백과 대소문자만 다른 같은 모델이 여러 번 등록된 경우"""
    groups: dict[tuple, list[dict]] = {}
    for r in _rows("SELECT id, model_name, source, price FROM products", path=path):
        key = (re.sub(r"\s+", "", (r["model_name"] or "")).lower(), r.get("source") or NO_VALUE)
        groups.setdefault(key, []).append(r)
    return [{"model_key": k[0], "source": k[1], "count": len(v), "ids": [x["id"] for x in v],
             "prices": sorted({x["price"] for x in v})}
            for k, v in groups.items() if k[0] and len(v) > 1]


CHECKS = {
    "필수항목_누락": find_missing,
    "가격_이상치": find_price_outliers,
    "부속품_의심": find_accessory_suspects,
    "중복_등록": find_duplicates,
}


def run_all(save: bool = False, path=None, out_dir=None) -> dict:
    """모든 검사를 돌려 건수를 돌려주고 save=True면 검사별 CSV도 저장한다"""
    result = {"빈칸_현황": missing_summary(path)}
    for name, fn in CHECKS.items():
        rows = fn(path=path)
        item = {"count": len(rows)}
        if save:
            item["report"] = save_report(name, rows, out_dir)
        result[name] = item
    return result


def save_report(name: str, rows: list[dict], out_dir: Path | None = None) -> str:
    """검수 결과를 CSV로 저장하고 파일 경로를 돌려준다"""
    out_dir = Path(out_dir or REPORT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w가-힣-]", "_", name)[:40] or "report"
    path = out_dir / f"{datetime.now():%Y%m%d_%H%M%S}_{safe}.csv"
    cols: list[str] = []
    for r in rows:
        cols += [c for c in r if c not in cols]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # 엑셀에서 한글이 깨지지 않게 BOM 포함
        w = csv.DictWriter(f, fieldnames=cols or ["결과"])
        w.writeheader()
        for r in rows:
            w.writerow({k: (", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in r.items()})
    return str(path)
