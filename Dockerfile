FROM python:3.11-slim

# Imposta il fuso orario italiano (Europe/Rome) per il calcolo finestra 08:30
ENV TZ=Europe/Rome
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Installa tzdata e certificati SSL
RUN apt-get update && apt-get install -y --no-install-recommends \
    tzdata \
    ca-certificates \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# Installa le dipendenze Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia il codice sorgente e la configurazione
COPY config.json .
COPY run_review.py .
COPY src/ ./src/
RUN mkdir -p /app/data /app/output

# Esegue l'invio della rassegna stampa quotidiana
CMD ["python3", "run_review.py", "--send"]
