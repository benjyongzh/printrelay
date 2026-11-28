FROM node:22.16.0-alpine AS ui
WORKDIR /src/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
FROM python:3.13.5-slim
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/requirements.lock ./
COPY backend/src ./src
RUN pip install --no-cache-dir --no-deps -r requirements.lock && pip install --no-cache-dir --no-deps .
COPY --from=ui /src/frontend/dist /app/static
USER 1000:1000
EXPOSE 8000
CMD ["uvicorn", "printrelay.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
