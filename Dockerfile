FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN python init_db.py

ENV PORT=8000
EXPOSE 8000

CMD ["sh", "-c", "waitress-serve --host=0.0.0.0 --port=${PORT} wsgi:app"]
