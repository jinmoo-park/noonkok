# Multi-stage build for Next.js + FastAPI
# Stage 1: Build Next.js
FROM node:20-alpine AS nextjs-builder

WORKDIR /app

# Copy package files
COPY package*.json ./
COPY next.config.js ./
COPY tsconfig.json ./
COPY postcss.config.js ./

# Install dependencies
RUN npm ci

# Copy app source
COPY app ./app

# Build Next.js
RUN npm run build

# Stage 2: Python backend
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies including Node.js
RUN apt-get update && apt-get install -y \
    libgl1 \
    libglib2.0-0 \
    curl \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Copy Python requirements
COPY backend/requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY backend ./backend

# Copy Next.js build from previous stage
COPY --from=nextjs-builder /app/.next ./.next
# Create empty public directory (Next.js may not have one)
RUN mkdir -p ./public
COPY --from=nextjs-builder /app/package*.json ./
COPY --from=nextjs-builder /app/node_modules ./node_modules

# Expose port
EXPOSE 8080

# Start both Next.js (port 3000) and FastAPI (port 8080)
# Use a simple script to run both processes
COPY start.sh /start.sh
RUN chmod +x /start.sh
CMD ["/start.sh"]
