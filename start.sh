#!/bin/bash
# Start Next.js and FastAPI together

# Start Next.js in background
npm start &

# Start FastAPI
uvicorn backend.main:app --host 0.0.0.0 --port 8080
