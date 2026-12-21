FROM python:3.14-slim
WORKDIR /srv/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DOCPILOT_CONTAINER=1
COPY requirements.txt ./
ARG PYTHON_INDEX=https://pypi.org/simple
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --index-url "$PYTHON_INDEX" --disable-pip-version-check \
    --require-hashes --only-binary=:all: -r requirements.txt && pip check
RUN mkdir -p /data/documents && chown 10001:10001 /data/documents
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER 10001:10001
EXPOSE 8001
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8001","--no-access-log","--no-server-header"]
