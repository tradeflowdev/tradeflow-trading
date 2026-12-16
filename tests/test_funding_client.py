"""자금 예약 응답의 주문/배정 대조와 불확실 결과 보존을 검증합니다."""
import asyncio
from decimal import Decimal
from uuid import uuid4
import httpx
import pytest
from tradeflow_trading.config import Settings
from tradeflow_trading.funding_client import FundingClient, FundingClientError

def test_matching_ids_and_no_secret_response():
    allocation,order=uuid4(),uuid4()
    settings=Settings(_env_file=None,mode="live",
        database_url="postgresql+psycopg://tradeflow_trading_live:unused@localhost/tradeflow_trading_live",
        funding_service_token="reservation-only-test")
    def handler(request):
        assert request.headers["X-Service-Token"]=="reservation-only-test"
        return httpx.Response(200,json=dict(order_id=str(order),allocation_id=str(allocation),market="KRW-BTC",
            budget="10000",order_amount="9995",fee_reserve="4.99750000",fee_rate="0.0005",state="reserved"))
    async def run():
        async with FundingClient(settings,transport=httpx.MockTransport(handler)) as client:
            result=await client.reserve(user_id=1,allocation_id=allocation,order_id=order,market="KRW-BTC",budget=Decimal("10000"))
            assert result.order_amount==Decimal("9995")
            with pytest.raises(FundingClientError):
                await client.reserve(user_id=1,allocation_id=allocation,order_id=uuid4(),market="KRW-BTC",budget=Decimal("10000"))
    asyncio.run(run())


@pytest.mark.parametrize("status,code",[(409,"rejected"),(503,"outcome_unknown"),(302,"outcome_unknown")])
def test_failure_does_not_auto_retry_or_release(status,code):
    settings=Settings(_env_file=None,mode="live",
        database_url="postgresql+psycopg://tradeflow_trading_live:unused@localhost/tradeflow_trading_live",
        funding_service_token="reservation-only-test")
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(status,headers={"Location":"https://example.com/"},json={"secret":"never-propagate"})
    async def run():
        async with FundingClient(settings,transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(FundingClientError) as e:
                await client.reserve(user_id=1,allocation_id=uuid4(),order_id=uuid4(),market="KRW-BTC",budget=Decimal("10000"))
            assert e.value.code==code and "never-propagate" not in str(e.value)
    asyncio.run(run())
    assert len(calls)==1
