FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1

# Install Dependencies
COPY axon-core/requirements.txt .
COPY axon-trigger/requirements.txt requirements-trigger.txt
RUN pip install --no-cache-dir -r requirements.txt -r requirements-trigger.txt

# Copy Source Code
COPY axon-core/ .
COPY axon-trigger/ /app/axon-trigger/

# Add trigger to python path
ENV PYTHONPATH="${PYTHONPATH}:/app/axon-trigger"

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
