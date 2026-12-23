FROM python:3.12-slim
RUN pip install --no-cache-dir uv==0.9.18
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
COPY services services
COPY packages packages
COPY tools/simulator tools/simulator
COPY alembic.ini .
USER 10001
CMD ["sh","-c","alembic upgrade head && exec uvicorn services.api.main:app --host 0.0.0.0 --no-access-log"]
