"""Trading → Asset의 실전 주문 전 자금 예약 경계입니다. 주문 전송 권한과 구분합니다."""
from decimal import Decimal, localcontext
from uuid import UUID
from urllib.parse import urlsplit
import httpx
from pydantic import BaseModel,ConfigDict,Field,field_validator
from tradeflow_trading.config import Settings


class FundingClientError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__("자금 예약 상태를 확인할 수 없습니다.")


class ReservedFunds(BaseModel):
    model_config = ConfigDict(frozen=True,extra="forbid",hide_input_in_errors=True)
    order_id: UUID
    allocation_id: UUID
    market: str = Field(pattern=r"^KRW-[A-Z0-9]{1,20}$")
    budget: Decimal = Field(gt=0,allow_inf_nan=False)
    order_amount: Decimal = Field(gt=0,allow_inf_nan=False)
    fee_reserve: Decimal = Field(ge=0,allow_inf_nan=False)
    fee_rate: Decimal = Field(ge=0,lt=1,allow_inf_nan=False)
    state: str = Field(pattern=r"^(reserved|sealed|released)$")
    @field_validator("budget","order_amount","fee_reserve","fee_rate",mode="before")
    @classmethod
    def require_string(cls,value):
        if not isinstance(value,str):
            raise ValueError("금액 문자열이 필요합니다.")
        return value


class FundingClient:
    def __init__(self,settings:Settings,*,transport=None):
        parts=urlsplit(str(settings.funding_base_url))
        if (settings.mode!="live" or settings.funding_service_token is None
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment or parts.path not in {"","/"}
                or any(c.isspace() for c in settings.funding_service_token.get_secret_value())):
            raise FundingClientError("configuration")
        self.http=httpx.AsyncClient(base_url=str(settings.funding_base_url),transport=transport,
                                    follow_redirects=False,trust_env=False)
        self.token=settings.funding_service_token

    async def __aenter__(self):
        await self.http.__aenter__()
        return self

    async def __aexit__(self,*args):
        await self.http.__aexit__(*args)

    async def _post(self,path,body):
        # 자동 재전송하지 않습니다. 결과 불확실 시에도 같은 주문 ID로 상태를 대조합니다.
        try:
            response=await self.http.post(path,json=body,headers={
                "X-Service-Token":self.token.get_secret_value(),"Cache-Control":"no-store"})
        except httpx.RequestError:
            raise FundingClientError("outcome_unknown") from None
        if response.status_code!=200:
            # 원문을 예외에 넣지 않고 명확한 거절과 결과 불확실을 구분합니다.
            raise FundingClientError("rejected" if response.status_code in {401,409,422} else "outcome_unknown")
        try:
            result=ReservedFunds.model_validate(response.json())
            with localcontext() as context:
                context.prec = 60
                if result.order_amount + result.fee_reserve > result.budget:
                    raise ValueError()
            return result
        except ValueError:
            raise FundingClientError("invalid_response") from None

    async def reserve(self,*,user_id:int,allocation_id:UUID,order_id:UUID,market:str,budget:Decimal):
        if type(user_id) is not int or user_id<=0 or not budget.is_finite() or budget<=0:
            raise ValueError("요청 소유자와 금액을 확인해 주세요.")
        result=await self._post("/internal/funding/reservations",dict(
            user_id=user_id,allocation_id=str(allocation_id),order_id=str(order_id),market=market,budget=str(budget)))
        if (result.order_id,result.allocation_id,result.market,result.budget)!=(order_id,allocation_id,market,budget):
            raise FundingClientError("invalid_response")
        return result

    async def transition(self,*,user_id:int,order_id:UUID,seal:bool):
        if type(user_id) is not int or user_id<=0:
            raise ValueError("요청 소유자를 확인해 주세요.")
        result=await self._post(f"/internal/funding/reservations/{order_id}/{'seal' if seal else 'release'}",
                                {"user_id":user_id})
        if result.order_id!=order_id or result.state!=("sealed" if seal else "released"):
            raise FundingClientError("invalid_response")
        # sealed는 자금 재사용 방지일 뿐 Upbit 실행자의 중복 실행 권한을 해결하지 않습니다.
        return result
