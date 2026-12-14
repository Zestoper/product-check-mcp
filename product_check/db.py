"""SQLite 연결과 읽기 전용 쿼리 실행"""
import os
import re
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "products.db"
MAX_ROWS = 200

# SELECT나 WITH로 시작하는 조회문 하나만 허용
_READ_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_BLOCKED = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|pragma|vacuum)\b", re.IGNORECASE)


def db_path() -> Path:
    return Path(os.environ.get("PRODUCT_DB", DEFAULT_DB))


def connect_ro(path: Path | None = None) -> sqlite3.Connection:
    """읽기 전용 모드로 연결 (DB 파일 자체가 쓰기 불가 상태로 열림)"""
    p = Path(path or db_path())
    if not p.exists():
        raise FileNotFoundError(f"DB 파일이 없습니다: {p} (먼저 load_data.py로 CSV를 적재하세요)")
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def check_query(sql: str) -> str:
    """조회문 하나인지 검사하고 끝의 세미콜론을 정리해서 돌려준다"""
    q = sql.strip().rstrip(";").strip()
    if ";" in q:
        raise ValueError("쿼리는 한 번에 하나만 실행할 수 있습니다")
    if not _READ_ONLY.match(q):
        raise ValueError("SELECT 또는 WITH로 시작하는 조회문만 실행할 수 있습니다")
    if _BLOCKED.search(q):
        raise ValueError("데이터를 바꾸는 명령은 실행할 수 없습니다")
    return q


def run_select(sql: str, path: Path | None = None, max_rows: int = MAX_ROWS) -> dict:
    q = check_query(sql)
    with connect_ro(path) as conn:
        cur = conn.execute(q)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(max_rows + 1)
    truncated = len(rows) > max_rows
    return {
        "columns": cols,
        "rows": [dict(r) for r in rows[:max_rows]],
        "row_count": min(len(rows), max_rows),
        "truncated": truncated,
    }


def schema(path: Path | None = None) -> dict:
    with connect_ro(path) as conn:
        tables = [r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        out = {}
        for t in tables:
            out[t] = [{"name": c["name"], "type": c["type"]}
                      for c in conn.execute(f"PRAGMA table_info('{t}')")]
    return out
