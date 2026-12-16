# 프로젝트에서 정한 Python 3.12 실행 환경을 사용합니다.
FROM python:3.12-slim

# .pyc 파일 생성을 끄고, 로그를 버퍼 대기 없이 표준 출력으로 전달합니다.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 이후 파일 복사와 실행 명령의 기준 디렉터리입니다.
WORKDIR /app

# 서비스 패키지와 pyproject.toml의 실행 의존성을 설치합니다.
COPY pyproject.toml ./
COPY src/ ./src/
# Common은 빌드 시 고정 URL로 설치합니다. 실행 시 GitHub에서 코드를 받지 않습니다.
RUN python -m pip install --no-cache-dir .
# 설치 검사만 수정할 때는 위 의존성 설치 계층을 재사용할 수 있도록 별도로 복사합니다.
COPY scripts/check-common-install.py ./scripts/check-common-install.py
RUN python scripts/check-common-install.py

# 같은 이미지에서 Alembic 명령으로 DB 변경 이력을 적용할 수 있게 합니다.
COPY alembic.ini ./
COPY alembic/ ./alembic/

# API와 마이그레이션 명령을 실행할 일반 사용자를 만듭니다.
RUN useradd --create-home --uid 10001 --user-group app
USER app

# 컨테이너 안에서 Uvicorn이 사용할 포트를 표시합니다.
# 호스트 접속이 필요할 때는 별도 port-forward로 연결합니다.
EXPOSE 8000

# 모든 컨테이너 네트워크 인터페이스에서 요청을 받도록 앱을 실행합니다.
CMD ["uvicorn", "tradeflow_trading.main:app", "--host", "0.0.0.0", "--port", "8000"]
