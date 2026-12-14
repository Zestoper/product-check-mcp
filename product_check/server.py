"""가전 상품 등록 검수 MCP 서버"""
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import checks, db

server = MCPServer(
    "product-check",
    instructions=(
        "가전 상품 데이터를 검수하는 도구입니다. "
        "데이터 구조를 모르면 먼저 get_schema를 호출하고 검수 전에는 missing_summary로 빈칸부터 확인하세요. "
        "run_sql은 읽기 전용이며 결과는 최대 200행입니다."
    ),
)


@server.tool(description="DB의 테이블과 컬럼 목록을 보여준다")
def get_schema() -> dict:
    return db.schema()


@server.tool(description="읽기 전용 SQL(SELECT 또는 WITH)을 실행한다. 데이터 변경은 막혀 있다")
def run_sql(sql: str) -> dict:
    try:
        return db.run_select(sql)
    except ValueError as e:  # 막힌 쿼리는 AI가 이해할 수 있는 도구 오류로 돌려준다
        raise ToolError(str(e)) from e


@server.tool(description="필수 항목(모델명 브랜드 카테고리 가격)이 비었거나 가격이 0 이하인 상품을 찾는다")
def find_missing(fields: list[str] | None = None) -> list[dict]:
    return checks.find_missing(fields)


@server.tool(description="카테고리 중앙값보다 지나치게 싸거나 비싼 가격을 찾는다. low와 high는 중앙값 대비 배수")
def find_price_outliers(category: str | None = None, low: float = 0.5, high: float = 2.0) -> list[dict]:
    return checks.find_price_outliers(category, low, high)


@server.tool(description=(
    "본품 목록에 섞인 부속품 의심 상품을 찾는다. 상품명에 부속품 단어(필터 리모컨 호환 등)가 있고 "
    "가격이 같은 카테고리 중앙값의 max_ratio배(기본 0.3) 미만이면 '부속품 의심'으로 판정한다. "
    "카테고리가 비었거나 같은 카테고리 상품이 3개 미만이면 '확인 필요'로 따로 표시한다"
))
def find_accessory_suspects(max_ratio: float = 0.3) -> list[dict]:
    return checks.find_accessory_suspects(max_ratio)


@server.tool(description="같은 판매처에 같은 모델이 중복 등록된 경우를 찾는다")
def find_duplicates() -> list[dict]:
    return checks.find_duplicates()


@server.tool(description="항목별 빈칸 수를 보여준다. 검수 전에 데이터가 제대로 들어왔는지 먼저 확인할 때 쓴다")
def missing_summary() -> dict:
    return checks.missing_summary()


@server.tool(description="네 가지 검사를 한 번에 돌려 건수를 알려 주고 save가 true면 검사별 CSV 리포트를 서버에서 바로 저장한다")
def run_all_checks(save: bool = True) -> dict:
    return checks.run_all(save=save)


@server.tool(description="검수 결과 행 목록을 CSV 리포트로 저장하고 파일 경로를 돌려준다 (행이 많으면 run_all_checks를 쓴다)")
def save_report(name: str, rows: list[dict]) -> str:
    return checks.save_report(name, rows)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
