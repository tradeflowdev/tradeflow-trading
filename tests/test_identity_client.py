"""실제 키 없이 내부 인증·회원 경계·장애 시 키 미노출을 검증합니다."""

import asyncio

import httpx
import pytest

from tradeflow_trading.config import Settings
from tradeflow_trading.identity_client import IdentityClient, IdentityCredentialsError


def settings(mode="live", token="test-service-token"):
    return Settings(
        _env_file=None, mode=mode,
        database_url=f"postgresql+psycopg://tradeflow_trading_{mode}:test-only@localhost/tradeflow_trading_{mode}",
        identity_service_token=token,
    )


def fetch(handler, *, user_id=42):
    async def run():
        async with IdentityClient(settings(), transport=httpx.MockTransport(handler)) as client:
            return await client.get_upbit_credentials(user_id)
    return asyncio.run(run())


PAYLOAD = {"credential_id": 7, "user_id": 42, "access_key": "fake-access-marker", "secret_key": "fake-secret-marker"}


def test_service_authentication_and_secret_masking():
    def handler(request):
        assert str(request.url) == "http://identity:8000/internal/credentials/upbit/42"
        assert request.headers["X-Service-Token"] == "test-service-token"
        assert "Authorization" not in request.headers
        return httpx.Response(200, json=PAYLOAD)
    credentials = fetch(handler)
    assert credentials.secret_key.get_secret_value() == "fake-secret-marker"
    assert "fake-secret-marker" not in repr(credentials)
    assert "fake-secret-marker" not in credentials.model_dump_json()


def test_other_members_key_is_never_accepted():
    with pytest.raises(IdentityCredentialsError) as caught:
        fetch(lambda request: httpx.Response(200, json=PAYLOAD | {"user_id": 99}))
    assert caught.value.kind == "invalid_response"


def test_malformed_key_response_does_not_expose_its_input():
    with pytest.raises(IdentityCredentialsError) as caught:
        fetch(lambda request: httpx.Response(200, json=PAYLOAD | {"secret_key": "private malformed marker"}))
    assert caught.value.kind == "invalid_response"
    assert "private malformed marker" not in str(caught.value)


@pytest.mark.parametrize("mode,token", [("paper", "test-service-token"), ("live", None)])
def test_paper_or_missing_authentication_never_gets_a_client(mode, token):
    with pytest.raises(IdentityCredentialsError) as caught:
        IdentityClient(settings(mode, token))
    assert caught.value.kind == "configuration"


@pytest.mark.parametrize("status,kind", [(401, "service_auth"), (404, "not_connected"), (503, "unavailable"), (302, "unavailable")])
def test_service_errors_never_echo_response_or_follow_redirects(status, kind):
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(status, text="private-error-marker", headers={"Location": "https://example.com/"})
    with pytest.raises(IdentityCredentialsError) as caught:
        fetch(handler)
    assert caught.value.kind == kind
    assert "private-error-marker" not in str(caught.value)
    assert len(requests) == 1


def test_network_error_does_not_expose_request_or_classify_upbit_key_as_invalid():
    def handler(request):
        raise httpx.ReadTimeout("private-network-marker", request=request)
    with pytest.raises(IdentityCredentialsError) as caught:
        fetch(handler)
    assert caught.value.kind == "network"
    assert "private-network-marker" not in str(caught.value)
    assert not hasattr(caught.value, "request")
