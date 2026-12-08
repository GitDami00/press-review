#!/bin/zsh
set -e

# ==============================================================================
# Deploy Automatizzato su Google Cloud Platform (Cloud Run Jobs + Cloud Scheduler)
# Rassegna Stampa Quotidiana — Ore 08:30 (Europe/Rome)
# ==============================================================================

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/google-cloud-sdk/bin:$PATH"

if ! command -v gcloud >/dev/null 2>&1; then
    echo "❌ Errore: Google Cloud CLI (gcloud) non trovato sul sistema."
    echo "Per installarlo rapidamente su macOS esegui:"
    echo "  curl https://sdk.cloud.google.com | bash"
    echo "oppure con Homebrew:"
    echo "  brew install --cask google-cloud-sdk"
    exit 1
fi

# Carica le variabili dal file .env locale
if [ ! -f ".env" ]; then
    echo "❌ Errore: File .env non trovato in $PROJECT_DIR"
    exit 1
fi

set -a
source .env
set +a

REGION="${GCP_REGION:-europe-west8}" # Regione Milano (oppure europe-west1)
JOB_NAME="press-review-job"
SCHEDULER_NAME="press-review-daily-830"

PROJECT_ID=$(gcloud config get-value project 2>/dev/null)
if [ -z "$PROJECT_ID" ] || [ "$PROJECT_ID" = "(unset)" ]; then
    echo "❌ Nessun progetto Google Cloud selezionato."
    echo "Esegui prima:"
    echo "  gcloud auth login"
    echo "  gcloud config set project IL_TUO_PROJECT_ID"
    exit 1
fi

BUCKET_NAME="${PROJECT_ID}-press-review-data"

echo "🚀 Avvio deploy su Google Cloud Platform"
echo "   Progetto : $PROJECT_ID"
echo "   Regione  : $REGION"
echo "   Orario   : 08:30 (Europe/Rome)"
echo "--------------------------------------------------"

echo "[1/5] Abilitazione API Google Cloud necessarie..."
gcloud services enable \
    run.googleapis.com \
    cloudbuild.googleapis.com \
    cloudscheduler.googleapis.com \
    storage.googleapis.com \
    artifactregistry.googleapis.com \
    --project="$PROJECT_ID"

echo "[2/5] Configurazione Cloud Storage Bucket ($BUCKET_NAME) per history.json..."
if ! gcloud storage buckets describe "gs://$BUCKET_NAME" --project="$PROJECT_ID" >/dev/null 2>&1; then
    gcloud storage buckets create "gs://$BUCKET_NAME" \
        --location="$REGION" \
        --project="$PROJECT_ID"
fi

if [ -f "data/history.json" ]; then
    echo "   -> Caricamento storico attuale (history.json) sul bucket..."
    gcloud storage cp "data/history.json" "gs://$BUCKET_NAME/history.json" --project="$PROJECT_ID"
fi

echo "[3/5] Build e Deploy del Cloud Run Job ($JOB_NAME)..."
gcloud run jobs deploy "$JOB_NAME" \
    --source . \
    --region "$REGION" \
    --project "$PROJECT_ID" \
    --task-timeout 15m \
    --max-retries 1 \
    --set-env-vars="TZ=Europe/Rome,GMAIL_ADDRESS=${GMAIL_ADDRESS},GMAIL_APP_PASSWORD=${GMAIL_APP_PASSWORD},RECIPIENT_EMAIL=${RECIPIENT_EMAIL},SMTP_SERVER=${SMTP_SERVER:-smtp.gmail.com},SMTP_PORT=${SMTP_PORT:-587},IMAP_SERVER=${IMAP_SERVER:-imap.gmail.com},IMAP_PORT=${IMAP_PORT:-993},GEMINI_API_KEY=${GEMINI_API_KEY}" \
    --add-volume="name=history-vol,type=cloud-storage,bucket=${BUCKET_NAME}" \
    --add-volume-mount="volume=history-vol,mount-path=/app/data"

echo "[4/5] Configurazione Cloud Scheduler ($SCHEDULER_NAME — ogni giorno alle 08:30 Europe/Rome)..."
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format="value(projectNumber)")
COMPUTE_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
JOB_URI="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/${JOB_NAME}:run"

if gcloud scheduler jobs describe "$SCHEDULER_NAME" --location="$REGION" --project="$PROJECT_ID" >/dev/null 2>&1; then
    gcloud scheduler jobs update http "$SCHEDULER_NAME" \
        --location="$REGION" \
        --schedule="30 8 * * *" \
        --time-zone="Europe/Rome" \
        --uri="$JOB_URI" \
        --http-method=POST \
        --oauth-service-account-email="$COMPUTE_SA" \
        --project="$PROJECT_ID"
else
    gcloud scheduler jobs create http "$SCHEDULER_NAME" \
        --location="$REGION" \
        --schedule="30 8 * * *" \
        --time-zone="Europe/Rome" \
        --uri="$JOB_URI" \
        --http-method=POST \
        --oauth-service-account-email="$COMPUTE_SA" \
        --project="$PROJECT_ID"
fi


echo "=================================================="
echo "✅ Deploy completato con successo!"
echo "Per eseguire un test immediato dal Cloud:"
echo "  gcloud run jobs execute $JOB_NAME --region $REGION"
