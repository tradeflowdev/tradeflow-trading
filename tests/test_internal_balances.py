"""내부 API의 서비스 인증·실전 경계·실패 응답과 키 미노출을 검증합니다."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient
import pytest

from tradeflow_trading import internal_balances
from tradeflow_trading.balance_service import LiveBalanceSnapshot
from tradeflow_trading.config import Settings
from tradeflow_trading.identity_client import IdentityCredentialsError
from tradeflow_trading.main import app
from tradeflow_trading.upbit_client import UpbitBalance, UpbitClientError


URL = "/internal/accounts/upbit/42/balances"
TOKEN = "asset-only-test-token"


@pytest.fixture
def api(monkeypatch):
    settings = Settings(
        _env_file=None, mode="live",
        database_url="postgresql+psycopg://tradeflow_trading_live:test@localhost/tradeflow_trading_live",
        asset_service_token=TOKEN,
    )
    monkeypatch.setattr(internal_balances, "get_settings", lambda: settings)
    calls = []

    class Service:
        error = None

        async def get_balances(self, user_id):
            calls.append(user_id)
            if self.error:
                raise self.error
            return LiveBalanceSnapshot(
                user_id=user_id, credential_id=7, fetched_at=datetime.now(timezone.utc),
                balances=(UpbitBalance(
                    currency="KRW", balance="1234.00000001", locked="0",
                    avg_buy_price="0", avg_buy_price_modified=False, unit_currency="KRW",
                ),),
            )

    service = Service()

    async def provide():
        yield service

    # 업무 흐름의 외부 HTTP 호출은 별도 통합 테스트에서 검증하고 여기서는 진입 경계를 확인합니다.
    app.dependency_overrides[internal_balances.get_balance_service] = provide
    with TestClient(app) as client:
        yield client, settings, service, calls
    app.dependency_overrides.clear()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer user-jwt"}, {"X-Service-Token": "identity-only-test-token"}])
def test_unauthorized_caller_never_queries_keys_or_balances(api, headers):
    client, _, _, calls = api
    response = client.get(URL, headers=headers)
    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"
    assert calls == []


@pytest.mark.parametrize("mode,token", [("paper", TOKEN), ("live", None), ("live", " ")])
def test_paper_or_unconfigured_service_fails_closed(api, mode, token):
    client, settings, _, calls = api
    settings.mode = mode
    settings.asset_service_token = None if token is None else type(settings.asset_service_token)(token)
    response = client.get(URL, headers={"X-Service-Token": TOKEN})
    assert response.status_code == 503
    assert calls == []


def test_authenticated_asset_receives_decimal_strings_and_no_keys(api):
    client, _, _, calls = api
    response = client.get(URL, headers={"X-Service-Token": TOKEN})
    assert response.status_code == 200
    assert calls == [42]
    assert response.json()["balances"][0]["balance"] == "1234.00000001"
    assert response.json()["credential_id"] == 7
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"
    assert "secret_key" not in response.text
    assert "access_key" not in response.text
    assert TOKEN not in response.text
    assert "/internal/accounts/upbit" not in client.get("/openapi.json").text


@pytest.mark.parametrize("error,status,source,kind", [
    (IdentityCredentialsError("not_connected", "등록된 연결 없음"), 404, "identity", "not_connected"),
    (IdentityCredentialsError("service_auth", "내부 인증 오류"), 503, "identity", "service_auth"),
    (UpbitClientError("key_expired", "키 만료"), 422, "upbit", "key_expired"),
    (UpbitClientError("network", "통신 오류"), 503, "upbit", "network"),
    (UpbitClientError("rate_limited", "요청 제한"), 503, "upbit", "rate_limited"),
])
def test_error_contract_preserves_source_without_login_401_or_empty_balance(api, error, status, source, kind):
    client, _, service, _ = api
    service.error = error
    response = client.get(URL, headers={"X-Service-Token": TOKEN})
    assert response.status_code == status
    assert response.json()["error"]["source"] == source
    assert response.json()["error"]["kind"] == kind
    assert "balances" not in response.json()
    assert response.headers["Cache-Control"] == "no-store"


def test_nonpositive_user_id_never_queries_exchange(api):
    client, _, _, calls = api
    assert client.get(URL.replace("/42/", "/0/"), headers={"X-Service-Token": TOKEN}).status_code == 422
    assert calls == []
