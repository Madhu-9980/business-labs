FROM python:3.13-slim

# Install Node.js 22 for the Inbox Agent service
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Node/TypeScript dependencies
COPY task2-inbox-agent/package*.json ./task2-inbox-agent/
RUN cd task2-inbox-agent && npm ci

# Copy application source
COPY . .

ENV PORTAL_HOST=0.0.0.0
ENV PORT=8000
EXPOSE 8000

CMD ["python", "run_all.py"]
