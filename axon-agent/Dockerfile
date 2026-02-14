FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Add this to ensure psutil works correctly in container
RUN apt-get update && apt-get install -y gcc python3-dev

COPY . .

# Default command can be overridden by docker-compose
CMD ["python", "main.py"]
