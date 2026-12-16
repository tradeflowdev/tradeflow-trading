# TradeFlow Trading

## Common 의존성 설치

`pyproject.toml`에 Common 0.4.0을 전체 커밋 SHA와 아카이브 SHA-256으로 고정했습니다. 형제 폴더의 Common을 COPY/import하거나 실행 시 다운로드하지 않습니다. 공개 GitHub 저장소의 고정 소스를 빌드 때 설치하므로 PAT·SSH 키·AWS 권한은 필요하지 않습니다.

```bash
# 서비스 저장소에서 Python 3.12 가상환경에 설치합니다.
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python scripts/check-common-install.py
.venv/bin/python -m pip check
```

설치 검사는 Common 버전·고정 URL·SHA-256과 실제 import 경로를 확인합니다. CI와 Docker도 같은 스크립트를 실행합니다. Common을 별도로 editable 설치하거나 PYTHONPATH로 다른 복사본을 우선하면 검사가 실패합니다. 서비스 자체는 위와 같이 editable 설치할 수 있습니다.

```bash
# 기존 서비스와 동일한 방식으로 저장소 하나만 빌드 context로 사용합니다.
docker build -t tradeflow-trading:local .
```

Dockerfile의 pip 설치 단계에서 Common도 이미지 안에 설치합니다. 컨테이너 실행 시 GitHub 연결은 필요하지 않습니다. 새 이미지 빌드만으로 kind에 자동 배포되지는 않습니다. 이번 변경은 패키지 설치 경로이며 실제 Outbox/Inbox 테이블 생성·Worker 실행·기존 조회 경로 변경은 포함하지 않습니다.

Common 업데이트/롤백은 Common 저장소의 `README.md`에 따라 검증한 커밋·해시와 검사 스크립트의 기대 버전을 함께 수정하는 서비스 PR로 진행합니다. `main`이나 이동 가능한 태그를 설치 대상으로 바꾸지 않습니다. 이 고정은 Common 소스를 대상으로 하며 모든 간접 의존성·베이스 이미지까지 잠그는 전체 lockfile은 아닙니다.
