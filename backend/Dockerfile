FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt && \
    groupadd --system odyssey && useradd --system --gid odyssey odyssey && \
    mkdir /data && chown odyssey:odyssey /data
COPY . .
USER odyssey
ENV ODYSSEY_DB_PATH=/data/odyssey.db
EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
