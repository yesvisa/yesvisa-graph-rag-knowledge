FROM python:3.12-slim
WORKDIR /app
COPY line_adapter/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY line_adapter /app/line_adapter
RUN useradd --uid 10001 --create-home appuser && mkdir -p /data && chown appuser:appuser /data
USER appuser
ENV LINE_EVENTS_DB=/data/events.sqlite3
EXPOSE 8080
CMD ["uvicorn", "line_adapter.app:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1", "--no-access-log"]
