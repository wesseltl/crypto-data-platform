FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir pandas

COPY . .

# the query API + dashboard
EXPOSE 8000
CMD ["python3", "marketdata/api.py", "8000"]

# to also run the live collector:  docker run ... python3 marketdata/collector.py BTC,ETH,SOL
