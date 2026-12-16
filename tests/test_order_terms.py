"""실제 주문 없는 수수료 조회의 서명·대상 대조·잘못된 응답 차단을 검증합니다."""
import asyncio
from hashlib import sha512
import httpx
import jwt
import pytest
from tradeflow_trading.identity_client import UpbitCredentials
from tradeflow_trading.upbit_client import UpbitClient,UpbitClientError

KEY=UpbitCredentials(user_id=1,credential_id=7,access_key="fake-access",secret_key="test-only-secret-material-" * 4)
def body():
    return dict(bid_fee="0.0005",market=dict(id="KRW-BTC",state="active",bid=dict(currency="KRW",min_total="5000"),
                max_total="1000000000",order_sides=["bid","ask"],bid_types=["price"]),bid_account=dict(currency="KRW",balance="30000"))

def fetch(handler):
    async def run():
        async with UpbitClient(transport=httpx.MockTransport(handler)) as client:
            return await client.get_order_terms(KEY,"KRW-BTC")
    return asyncio.run(run())

def test_signed_query_and_read_only_request():
    nonces=[]
    def handler(request):
        assert request.method=="GET" and request.url.path=="/v1/orders/chance"
        signed=jwt.decode(request.headers["Authorization"][7:],KEY.secret_key.get_secret_value(),algorithms=["HS512"])
        assert signed["query_hash"]==sha512(b"market=KRW-BTC").hexdigest()
        assert signed["query_hash_alg"]=="SHA512"
        nonces.append(signed["nonce"])
        return httpx.Response(200,json=body())
    assert fetch(handler)["fee_rate"]=="0.0005"
    fetch(handler)
    assert nonces[0]!=nonces[1]

@pytest.mark.parametrize("case",["float","wrong_market","inactive","negative","missing_price","invalid_min"])
def test_invalid_terms_are_not_success(case):
    data=body()
    if case=="float":data["bid_fee"]=0.0005
    elif case=="wrong_market":data["market"]["id"]="KRW-ETH"
    elif case=="inactive":data["market"]["state"]="suspended"
    elif case=="negative":data["bid_account"]["balance"]="-1"
    elif case=="missing_price":data["market"]["bid_types"]=["limit"]
    else:data["market"]["bid"]["min_total"]="NaN"
    with pytest.raises(UpbitClientError) as e:fetch(lambda _:httpx.Response(200,json=data))
    assert e.value.kind=="invalid_response"
