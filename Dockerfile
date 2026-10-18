FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

# Canale SSAP principale (3000) e Pointer telecomando (3001)
EXPOSE 3000 3001

ENV PYTHONUNBUFFERED=1

CMD ["python", "server.py"]