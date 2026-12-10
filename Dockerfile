# ---------- Stage 1：建置 Vue 前端 ----------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------- Stage 2：FastAPI 模擬引擎 + 靜態前端 ----------
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SEMIGEM_DIST=/app/dist
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/semigem ./semigem
COPY --from=web /web/dist ./dist
EXPOSE 8000
# 雲端平台 (Render / Fly.io / Railway) 會注入 $PORT
CMD ["sh", "-c", "uvicorn semigem.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
