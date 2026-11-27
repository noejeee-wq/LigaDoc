FROM node:24-slim AS web
WORKDIR /web/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home metida
COPY *.py ./
COPY static ./static
COPY --from=web /web/static/app ./static/app
COPY content ./content
COPY legal-documents ./legal-documents
COPY deploy/backup.py ./deploy/backup.py
RUN mkdir -p /data && chown metida:metida /data
USER metida
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health/ready',timeout=3)"
CMD ["python", "app.py"]
