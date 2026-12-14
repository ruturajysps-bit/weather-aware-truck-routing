# One image: build the React app with Node, then serve it and the API with Django.

FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_DEBUG=0 \
    CACHE_DIR=/tmp/django-cache \
    PORT=8000
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=frontend /app/frontend/dist frontend/dist
# WhiteNoise serves the .gz copies made here (the JS bundle is 1.3 MB raw, 0.4 MB gzipped).
RUN python -m whitenoise.compress /app/frontend/dist
WORKDIR /app/backend
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput
RUN useradd --create-home app
USER app
EXPOSE 8000
# One process with threads: requests mostly wait on the APIs, and a single
# process keeps the OSRM one-request-per-second limit exact.
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT} --workers 1 --threads 8 --timeout 90 --access-logfile -"]
