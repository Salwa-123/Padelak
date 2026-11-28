FROM python:3.14-slim

WORKDIR /code
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
# Page photos/videos (home, shop, ...). Copied into the media volume the first time it's created.
COPY media/pages ./media/pages

# Don't run as root.
RUN useradd --create-home padelak && chown -R padelak /code
USER padelak

EXPOSE 8000
# --proxy-headers: trust X-Forwarded-* from the reverse proxy (Nginx / Caddy / the cloud load balancer)
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli sync-page-media && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_WORKERS:-2} --proxy-headers --forwarded-allow-ips='*'"]
