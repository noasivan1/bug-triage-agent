FROM python:3.12-slim

# Stream output line-by-line instead of buffering, and don't write .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source only. The API key is never baked in; it's passed at runtime.
COPY *.py ./

CMD ["python", "main.py"]
