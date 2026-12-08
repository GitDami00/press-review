#!/bin/zsh

# Directory del progetto
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR" || exit 1

# Path standard
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

LOG_FILE="$PROJECT_DIR/logs/automation.log"
mkdir -p "$PROJECT_DIR/logs"

echo "==================================================" >> "$LOG_FILE"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Avvio Rassegna Stampa Quotidiana" >> "$LOG_FILE"

# Se il Mac è appena uscito dallo stop, attendi che il Wi-Fi / rete sia connesso (fino a 45 secondi)
ONLINE=0
for i in {1..15}; do
    if ping -c 1 -t 2 8.8.8.8 >/dev/null 2>&1 || ping -c 1 -t 2 1.1.1.1 >/dev/null 2>&1; then
        ONLINE=1
        break
    fi
    echo "[$(date '+%H:%M:%S')] In attesa di connessione di rete..." >> "$LOG_FILE"
    sleep 3
done

if [ $ONLINE -eq 0 ]; then
    echo "[$(date '+%H:%M:%S')] ERRORE: Connessione di rete non disponibile dopo 45s. Annullamento esecuzione." >> "$LOG_FILE"
    exit 1
fi

echo "[$(date '+%H:%M:%S')] Rete attiva. Esecuzione run_review.py --send..." >> "$LOG_FILE"

# Esecuzione dell'invio rassegna con l'interprete dell'ambiente virtuale
"$PROJECT_DIR/.venv/bin/python3" "$PROJECT_DIR/run_review.py" --send >> "$LOG_FILE" 2>&1
EXIT_CODE=$?

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Fine esecuzione (exit code: $EXIT_CODE)" >> "$LOG_FILE"
exit $EXIT_CODE
