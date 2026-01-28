#!/bin/bash
# Start Next.js and FastAPI together
# Next.js runs on the main port (8080), FastAPI runs on internal port (8081)
# Next.js API routes proxy to FastAPI

# Use PORT environment variable if set (Cloud Run sets this), otherwise default to 8080
PORT=${PORT:-8080}
FASTAPI_PORT=8081

# Set PYTHONPATH to include backend directory so Python can find modules
export PYTHONPATH=/app/backend:$PYTHONPATH

# Export FastAPI port for Next.js API routes
export FASTAPI_PORT=$FASTAPI_PORT

# Start FastAPI in background on internal port
cd /app/backend && uvicorn main:app --host 0.0.0.0 --port $FASTAPI_PORT &

# Wait a moment for FastAPI to start
sleep 2

# Start Next.js on the main port (Cloud Run requirement)
cd /app && npm start -- -p $PORT -H 0.0.0.0
