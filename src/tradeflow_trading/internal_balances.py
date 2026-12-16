"""Asset 전용 실전 잔고 조회 API입니다. 사용자 JWT만으로는 호출할 수 없습니다."""

from collections.abc import AsyncIterator
from hmac import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse

from tradeflow_trading.balance_service import LiveBalanceService
from tradeflow_trading.config import get_settings
from tradeflow_trading.identity_client import IdentityClient, IdentityCredentialsError
from tradeflow_trading.upbit_client import UpbitClient, UpbitClientError


CACHE_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def require_asset_service(request: Request) -> None:
    """실전 모드와 전용 인증값을 확인한 뒤에만 키 조회 흐름으로 진입합니다."""
    settings = get_settings()
    expected = settings.asset_service_token
    if settings.mode != "live" or expected is None or any(
        char.isspace() for char in expected.get_secret_value()
    ):
        raise HTTPException(503, "실전 잔고 조회 인증 설정이 준비되지 않았습니다.", headers=CACHE_HEADERS)
    supplied = request.headers.get("X-Service-Token")
    if not supplied or not compare_digest(
        supplied.encode("utf-8"), expected.get_secret_value().encode("utf-8"),
    ):
        raise HTTPException(401, "내부 서비스 인증에 실패했습니다.", headers=CACHE_HEADERS)


async def get_balance_service(
    _: Annotated[None, Depends(require_asset_service)],
) -> AsyncIterator[LiveBalanceService]:
    """인증 이후에 연결 풀을 준비하고 요청이 끝나면 닫습니다."""
    try:
        async with IdentityClient(get_settings()) as identity, UpbitClient() as upbit:
            yield LiveBalanceService(identity, upbit)
    except IdentityCredentialsError:
        # 내부 인증·설정 오류를 사용자 Upbit 키 오류로 전달하지 않습니다.
        raise HTTPException(503, "내부 키 조회 서비스를 준비할 수 없습니다.", headers=CACHE_HEADERS) from None


def failure(status: int, source: str, kind: str, message: str) -> JSONResponse:
    """후속 Asset 클라이언트가 장애 위치와 종류를 구분할 수 있는 고정 형식입니다."""
    return JSONResponse(
        status_code=status, headers=CACHE_HEADERS,
        content={"error": {"source": source, "kind": kind, "message": message}},
    )


# Swagger 비노출과 별개로 실제 서비스 인증을 요구합니다.
router = APIRouter(
    prefix="/internal/accounts/upbit", include_in_schema=False,
    dependencies=[Depends(require_asset_service)],
)


@router.get("/{user_id}/balances")
async def balances(
    user_id: Annotated[int, Path(gt=0)],
    service: Annotated[LiveBalanceService, Depends(get_balance_service)],
) -> JSONResponse:
    """Asset은 자신의 사용자 인증에서 얻은 회원 ID로 호출해야 합니다."""
    try:
        snapshot = await service.get_balances(user_id)
    except IdentityCredentialsError as error:
        status = 404 if error.kind == "not_connected" else 503
        return failure(status, "identity", error.kind, str(error))
    except UpbitClientError as error:
        # 거래소 인증 오류에 HTTP 401을 쓰면 사용자 로그인 오류와 혼동되므로 분리합니다.
        status = 422 if error.kind in {
            "key_expired", "authentication", "permission", "ip_restricted",
        } else 503
        return failure(status, "upbit", error.kind, str(error))
    # Decimal은 문자열로 직렬화합니다. 키·암호문·인증 헤더는 스냅샷에 없습니다.
    return JSONResponse(content=snapshot.model_dump(mode="json"), headers=CACHE_HEADERS)


@router.get("/{user_id}/order-terms/{market}")
async def order_terms(
    user_id: Annotated[int, Path(gt=0)],
    market: Annotated[str, Path(pattern=r"^KRW-[A-Z0-9]{1,20}$")],
    service: Annotated[LiveBalanceService, Depends(get_balance_service)],
) -> JSONResponse:
    # 기존 Asset 전용 인증을 재사용하며 실제 주문 엔드포인트는 노출하지 않습니다.
    try:
        terms = await service.get_order_terms(user_id, market)
    except IdentityCredentialsError as error:
        return failure(404 if error.kind == "not_connected" else 503, "identity", error.kind, str(error))
    except UpbitClientError as error:
        return failure(422 if error.kind in {"key_expired", "authentication", "permission", "ip_restricted"} else 503,
                       "upbit", error.kind, str(error))
    return JSONResponse(content=terms, headers=CACHE_HEADERS)
