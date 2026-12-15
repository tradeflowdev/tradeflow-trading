"""잔고 정밀도·인증·실패 분류를 검증합니다. 실제 키나 주문을 사용하지 않습니다."""

import asyncio
from decimal import Decimal

import httpx
import jwt
import pytest

from tradeflow_trading.identity_client import UpbitCredentials
from tradeflow_trading.upbit_client import UpbitClient, UpbitClientError


CREDENTIALS = UpbitCredentials(
    credential_id=7, user_id=42, access_key="fake-access-marker",
    secret_key="test-only-secret-material-" * 4,
)
BALANCE = {
    "currency": "BTC", "balance": "0.12345678901234567890123456789",
    "locked": "0.00000001", "avg_buy_price": "125000000.1234",
    "avg_buy_price_modified": False, "unit_currency": "KRW",
}


def fetch(handler):
    async def run():
        async with UpbitClient(transport=httpx.MockTransport(handler)) as client:
            return await client.get_balances(CREDENTIALS)
    return asyncio.run(run())


def test_read_only_request_uses_new_signed_nonce_and_preserves_decimal_precision():
    nonces = []
    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == "https://api.upbit.com/v1/accounts"
        assert "X-Service-Token" not in request.headers
        payload = jwt.decode(
            request.headers["Authorization"].removeprefix("Bearer "),
            CREDENTIALS.secret_key.get_secret_value(), algorithms=["HS512"],
        )
        assert payload["access_key"] == CREDENTIALS.access_key.get_secret_value()
        assert set(payload) == {"access_key", "nonce"}
        nonces.append(payload["nonce"])
        return httpx.Response(200, json=[BALANCE])
    first = fetch(handler)[0]
    fetch(handler)
    assert nonces[0] != nonces[1]
    assert first.balance == Decimal(BALANCE["balance"])
    assert first.locked == Decimal("0.00000001")
    assert "fake-access-marker" not in first.model_dump_json()


def test_empty_account_is_a_valid_empty_list():
    assert fetch(lambda request: httpx.Response(200, json=[])) == []


@pytest.mark.parametrize("body", [
    {}, [BALANCE | {"balance": -1}], [BALANCE | {"balance": 0.1}],
    [BALANCE | {"balance": "NaN"}], [BALANCE | {"locked": "Infinity"}],
    [BALANCE | {"locked": "-1"}], [BALANCE, BALANCE],
    [BALANCE | {"avg_buy_price_modified": "false"}],
])
def test_malformed_balance_is_not_treated_as_zero(body):
    with pytest.raises(UpbitClientError) as caught:
        fetch(lambda request: httpx.Response(200, json=body))
    assert caught.value.kind == "invalid_response"


@pytest.mark.parametrize("status,name,kind", [
    (401, "expired_access_key", "key_expired"),
    (401, "jwt_verification", "authentication"),
    (403, "out_of_scope", "permission"),
    (401, "no_authorization_ip", "ip_restricted"),
    (401, "nonce_used", "request_rejected"),
    (429, "expired_access_key", "rate_limited"),
    (503, "expired_access_key", "unavailable"),
    (302, "expired_access_key", "request_rejected"),
])
def test_errors_do_not_echo_external_messages_or_follow_redirects(status, name, kind):
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(
            status, json={"error": {"name": name, "message": "private-response-marker"}},
            headers={"Location": "https://example.com/"},
        )
    with pytest.raises(UpbitClientError) as caught:
        fetch(handler)
    assert caught.value.kind == kind
    assert "private-response-marker" not in str(caught.value)
    assert not hasattr(caught.value, "response")
    assert len(requests) == 1


def test_timeout_does_not_become_invalid_key_or_leak_authorization(caplog):
    def handler(request):
        raise httpx.ReadTimeout(request.headers["Authorization"], request=request)
    with pytest.raises(UpbitClientError) as caught:
        fetch(handler)
    assert caught.value.kind == "network"
    assert "Bearer " not in str(caught.value)
    assert not hasattr(caught.value, "request")
    assert "Bearer " not in caplog.text


def test_non_json_success_is_not_an_empty_account():
    with pytest.raises(UpbitClientError) as caught:
        fetch(lambda request: httpx.Response(200, text="private-response-marker"))
    assert caught.value.kind == "invalid_response"
    assert "private-response-marker" not in str(caught.value)
