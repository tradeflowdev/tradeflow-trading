"""실전 Trading의 Upbit 잔고 조회입니다. 주문이나 키 상태 변경은 수행하지 않습니다."""

from decimal import Decimal
from hashlib import sha512
from urllib.parse import urlencode
import re
from typing import Literal
from uuid import uuid4

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, Field, field_validator

from tradeflow_trading.identity_client import UpbitCredentials


class UpbitBalance(BaseModel):
    """거래소 가용·잠금 잔고이며 TradeFlow 전략 포지션이나 예약금과는 별개입니다."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)
    currency: str = Field(min_length=1, strict=True)
    balance: Decimal = Field(ge=0, allow_inf_nan=False)
    locked: Decimal = Field(ge=0, allow_inf_nan=False)
    avg_buy_price: Decimal = Field(ge=0, allow_inf_nan=False)
    avg_buy_price_modified: bool = Field(strict=True)
    unit_currency: str = Field(min_length=1, strict=True)

    @field_validator("balance", "locked", "avg_buy_price", mode="before")
    @classmethod
    def require_decimal_string(cls, value: object) -> object:
        # Upbit의 금액 문자열을 그대로 Decimal로 읽으며 float·bool 변환은 거절합니다.
        if not isinstance(value, str) or not value or value.strip() != value:
            raise ValueError("금액 문자열이 필요합니다.")
        return value


ErrorKind = Literal[
    "key_expired", "authentication", "permission", "ip_restricted",
    "network", "rate_limited", "unavailable", "request_rejected", "invalid_response",
]


class UpbitClientError(Exception):
    """원본 요청·인증 헤더·거래소 응답을 포함하지 않는 오류입니다."""

    def __init__(self, kind: ErrorKind, message: str) -> None:
        self.kind = kind
        super().__init__(message)


def response_error(response: httpx.Response) -> UpbitClientError:
    """알려진 오류만 분류합니다. 모든 401을 키 만료로 판단하지 않습니다."""
    if response.status_code in {418, 429}:
        return UpbitClientError("rate_limited", "Upbit 요청이 제한되었습니다. 잠시 후 다시 시도해 주세요.")
    if response.status_code >= 500:
        return UpbitClientError("unavailable", "Upbit 응답에 문제가 있습니다. 잠시 후 다시 시도해 주세요.")
    try:
        body = response.json()
        error = body.get("error") if isinstance(body, dict) else None
        name = error.get("name") if isinstance(error, dict) else None
    except ValueError:
        name = None
    if response.status_code in {401, 403} and isinstance(name, str):
        errors = {
            "expired_access_key": ("key_expired", "Upbit API Key가 만료되었습니다. 새 키를 등록해 주세요."),
            "jwt_verification": ("authentication", "Upbit 인증에 실패했습니다. 키와 인증 설정을 확인해 주세요."),
            "out_of_scope": ("permission", "Upbit API Key에 자산조회 권한이 필요합니다."),
            "no_authorization_ip": ("ip_restricted", "Upbit API Key의 허용 IP 설정을 확인해 주세요."),
        }
        if name in errors:
            return UpbitClientError(*errors[name])
    return UpbitClientError("request_rejected", "Upbit 잔고 조회 요청이 거절되었습니다.")


class UpbitClient:
    """한국 Upbit HTTPS 주소로만 조회하며 키·인증 헤더를 클라이언트에 저장하지 않습니다."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        # 리다이렉트에 인증을 전달하지 않으며 시스템 프록시를 사용하지 않습니다.
        # HTTPX 기본 타임아웃을 사용하고 자동 재시도 정책은 후속 단계에서 정합니다.
        self._http = httpx.AsyncClient(
            base_url="https://api.upbit.com", transport=transport,
            follow_redirects=False, trust_env=False,
        )

    async def __aenter__(self) -> "UpbitClient":
        await self._http.__aenter__()
        return self

    async def __aexit__(self, *args) -> None:
        await self._http.__aexit__(*args)

    async def get_balances(self, credentials: UpbitCredentials) -> list[UpbitBalance]:
        """자산조회만 수행합니다. 실패를 빈 잔고나 전략 전체 취소로 바꾸지 않습니다."""
        # 파라미터 없는 GET이므로 query_hash 없이 매 요청 새 nonce로 서명합니다.
        token = jwt.encode(
            {"access_key": credentials.access_key.get_secret_value(), "nonce": str(uuid4())},
            credentials.secret_key.get_secret_value(), algorithm="HS512",
        )
        try:
            response = await self._http.get(
                "/v1/accounts", headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.RequestError:
            raise UpbitClientError("network", "Upbit에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.") from None
        if response.status_code != 200:
            raise response_error(response)
        try:
            body = response.json()
            if not isinstance(body, list):
                raise ValueError("잔고 목록이 아닙니다.")
            balances = [UpbitBalance.model_validate(item) for item in body]
            if len({item.currency for item in balances}) != len(balances):
                raise ValueError("중복 자산 응답입니다.")
            return balances
        except ValueError:
            # 파싱 실패에도 원본 응답이나 키가 예외 메시지로 전달되지 않게 합니다.
            raise UpbitClientError("invalid_response", "Upbit 잔고 응답 형식을 확인할 수 없습니다.") from None


    async def get_order_terms(self, credentials: UpbitCredentials, market: str) -> dict:
        """현재 계정의 KRW 시장가 매수 조건만 조회합니다. 주문은 만들지 않습니다."""
        if not re.fullmatch(r"KRW-[A-Z0-9]{1,20}", market):
            raise ValueError("KRW 종목 코드가 필요합니다.")
        query = urlencode({"market": market})
        token = jwt.encode(
            {"access_key": credentials.access_key.get_secret_value(), "nonce": str(uuid4()),
             "query_hash": sha512(query.encode()).hexdigest(), "query_hash_alg": "SHA512"},
            credentials.secret_key.get_secret_value(), algorithm="HS512",
        )
        try:
            response = await self._http.get("/v1/orders/chance?" + query,
                                            headers={"Authorization": f"Bearer {token}"})
        except httpx.RequestError:
            raise UpbitClientError("network", "Upbit 주문 조건을 조회하지 못했습니다.") from None
        if response.status_code != 200:
            raise response_error(response)
        try:
            body = response.json()
            info = body["market"]
            account = body["bid_account"]
            def amount(value):
                if not isinstance(value, str) or not value or value.strip() != value:
                    raise ValueError()
                number = Decimal(value)
                if not number.is_finite() or number < 0:
                    raise ValueError()
                return number
            fee, minimum, maximum = amount(body["bid_fee"]), amount(info["bid"]["min_total"]), amount(info["max_total"])
            available = amount(account["balance"])
            if (info["id"] != market or info["state"] != "active"
                    or info["bid"]["currency"] != "KRW" or account["currency"] != "KRW"
                    or "bid" not in info["order_sides"] or "price" not in info["bid_types"]
                    or fee >= 1 or minimum <= 0 or maximum < minimum):
                raise ValueError()
            return {"market": market, "fee_rate": str(fee), "min_total": str(minimum),
                    "max_total": str(maximum), "available": str(available)}
        except (ValueError, KeyError, TypeError, ArithmeticError):
            raise UpbitClientError("invalid_response", "Upbit 주문 조건을 확인할 수 없습니다.") from None
