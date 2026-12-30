FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY alembic.ini .
COPY migrations migrations
COPY contracts contracts
COPY backend backend
COPY sdk sdk
COPY enterprise_sandbox enterprise_sandbox
COPY benchmarks/run.py benchmarks/run.py
CMD ["python","-m","backend.worker"]
