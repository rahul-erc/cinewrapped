FROM python:3.12-slim

WORKDIR /srv/cinewrapped

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY frontend ./frontend
COPY data/cineledger.db ./data/cineledger.db
COPY data/real_posters ./data/real_posters

# Entry script copies bundled seed DB to $DB_PATH if pointing at an empty persistent disk
RUN printf '#!/bin/sh\nset -e\nif [ -n "$DB_PATH" ] && [ ! -f "$DB_PATH" ] && [ -f /srv/cinewrapped/data/cineledger.db ]; then\n  mkdir -p "$(dirname "$DB_PATH")"\n  cp /srv/cinewrapped/data/cineledger.db "$DB_PATH"\nfi\nexec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"\n' > /srv/cinewrapped/start.sh \
    && chmod +x /srv/cinewrapped/start.sh

EXPOSE 8000
CMD ["/srv/cinewrapped/start.sh"]
