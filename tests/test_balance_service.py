"""두 HTTP 경계를 함께 통과하며 회원별 키 선택과 오류 전달·키 미노출을 검증합니다."""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import jwt
import pytest

from tradeflow_trading.balance_service import LiveBalanceService
from tradeflow_trading.config import Settings
from tradeflow_trading.identity_client import IdentityClient, IdentityCredentialsError
from tradeflow_trading.upbit_client import UpbitClient, UpbitClientError


def query(identity_handler, upbit_handler, user_ids=(42,)):
    settings = Settings(
        _env_file=None, mode="live",
        database_url="postgresql+psycopg://tradeflow_trading_live:test@localhost/tradeflow_trading_live",
        identity_service_token="test-service-token",
    )

    async def run():
        async with (
            IdentityClient(settings, transport=httpx.MockTransport(identity_handler)) as identity,
            UpbitClient(transport=httpx.MockTransport(upbit_handler)) as upbit,
        ):
            service = LiveBalanceService(identity, upbit)
            return [await service.get_balances(user_id) for user_id in user_ids]
    return asyncio.run(run())


def credentials(user_id):
    return {
        "credential_id": user_id + 100, "user_id": user_id,
        "access_key": f"fake-access-{user_id}", "secret_key": f"test-secret-{user_id}-" * 8,
    }


def test_each_user_gets_own_key_and_snapshot_never_contains_keys():
    events = []
    def identity(request):
        user_id = int(request.url.path.rsplit("/", 1)[1])
        events.append(("identity", user_id))
        assert request.headers["X-Service-Token"] == "test-service-token"
        return httpx.Response(200, json=credentials(user_id))

    def upbit(request):
        user_id = events[-1][1]
        events.append(("upbit", user_id))
        assert "X-Service-Token" not in request.headers
        payload = jwt.decode(
            request.headers["Authorization"].removeprefix("Bearer "),
            credentials(user_id)["secret_key"], algorithms=["HS512"],
        )
        assert payload["access_key"] == credentials(user_id)["access_key"]
        return httpx.Response(200, json=[{
            "currency": "KRW", "balance": "1234.00000001", "locked": "5000",
            "avg_buy_price": "0", "avg_buy_price_modified": False, "unit_currency": "KRW",
        }])

    before = datetime.now(timezone.utc)
    snapshots = query(identity, upbit, (42, 99))
    assert events == [("identity", 42), ("upbit", 42), ("identity", 99), ("upbit", 99)]
    for snapshot, user_id in zip(snapshots, (42, 99)):
        assert snapshot.user_id == user_id
        assert snapshot.credential_id == user_id + 100
        assert before <= snapshot.fetched_at <= datetime.now(timezone.utc)
        assert snapshot.balances[0].balance == Decimal("1234.00000001")
        serialized = snapshot.model_dump_json()
        assert "access_key" not in serialized
        assert "secret_key" not in serialized
        assert "fake-access" not in serialized
        assert "test-secret" not in serialized


@pytest.mark.parametrize("status,other_user,kind", [
    (401, False, "service_auth"), (404, False, "not_connected"),
    (503, False, "unavailable"), (200, True, "invalid_response"),
])
def test_identity_failure_or_other_users_key_never_reaches_upbit(status, other_user, kind):
    def upbit(request):
        pytest.fail("키 조회 검증 실패 후 거래소를 호출하면 안 됩니다.")
    with pytest.raises(IdentityCredentialsError) as caught:
        query(lambda request: httpx.Response(status, json=credentials(99 if other_user else 42)), upbit)
    assert caught.value.kind == kind


@pytest.mark.parametrize("status,name,kind", [
    (401, "expired_access_key", "key_expired"),
    (429, "private-response-marker", "rate_limited"),
    (503, "private-response-marker", "unavailable"),
])
def test_upbit_failure_is_preserved_instead_of_empty_snapshot(status, name, kind):
    with pytest.raises(UpbitClientError) as caught:
        query(
            lambda request: httpx.Response(200, json=credentials(42)),
            lambda request: httpx.Response(status, json={"error": {"name": name}}),
        )
    assert caught.value.kind == kind
    assert "private-response-marker" not in str(caught.value)


def test_successful_empty_account_still_has_member_and_connection_metadata():
    snapshot, = query(
        lambda request: httpx.Response(200, json=credentials(42)),
        lambda request: httpx.Response(200, json=[]),
    )
    assert snapshot.user_id == 42
    assert snapshot.credential_id == 142
    assert snapshot.balances == ()
