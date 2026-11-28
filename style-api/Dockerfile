FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir uvicorn

COPY . .

# 會變動的資料（API Key、用量紀錄、生成結果）放到 /app/data，
# 由 compose 掛到主機的 data/style-api，重建容器也不會不見
RUN mkdir -p /app/data/results \
 && rm -rf results api_keys.json usage.jsonl \
 && ln -s /app/data/results results \
 && ln -s /app/data/api_keys.json api_keys.json \
 && ln -s /app/data/usage.jsonl usage.jsonl

EXPOSE 8100
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8100"]
