FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
EXPOSE 8100
CMD ["uvicorn", "mock_enterprise.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8100"]
