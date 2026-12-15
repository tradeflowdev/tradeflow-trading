"""Trading 서비스의 HTTP API 진입점입니다."""

from fastapi import FastAPI

from tradeflow_trading.internal_balances import router as internal_balances_router


# Uvicorn이 불러와 실행할 앱입니다. 제목과 버전은 API 문서에도 표시됩니다.
app = FastAPI(
    title="TradeFlow Trading API",
    version="0.1.0",
)

# Asset 전용 API는 내부 서비스 인증을 별도로 요구합니다.
app.include_router(internal_balances_router)


# HTTP 요청을 처리할 수 있는지 확인하는 생존 상태 검사입니다.
# 외부 시스템 장애로 앱을 불필요하게 재시작하지 않도록 DB는 검사하지 않습니다.
@app.get("/health/live", tags=["health"], summary="서비스 생존 상태 확인")
async def health_live() -> dict[str, str]:
    return {"status": "ok"}
