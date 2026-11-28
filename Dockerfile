FROM python:3.14-slim

WORKDIR /code
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
COPY web ./web
# Page photos/videos (home, shop, ...). Copied into the media volume the first time it's created.
COPY media/pages ./media/pages
COPY docker/start.sh ./start.sh

# Don't run as root.
RUN useradd --create-home padelak && chmod +x start.sh && chown -R padelak /code
USER padelak

EXPOSE 8000
CMD ["./start.sh"]
