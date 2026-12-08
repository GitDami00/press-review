# Press Review

A personal morning digest. Every day at 08:30 it collects the newsletters and YouTube videos published in the last 24 hours, summarises them with Google Gemini, and sends one email that reads like a newspaper page.

I built it for myself with an AI coding agent (Antigravity), to stop opening a dozen newsletters and videos one by one. The summaries and the email are in Italian.

## How it works

1. **Collect.** Reads the configured newsletters from Gmail (IMAP, filtered by sender and subject) and the latest videos and live streams of the configured YouTube channels (YouTube Data API, transcripts when available).
2. **Summarise.** Gemini writes one paragraph per item and decides how much space it deserves:
   - `COMPLETO`: a full article (180-250 words) for core topics: geopolitics, economy, business strategy, AI, science, culture;
   - `SPUNTO`: two or three lines for secondary items (tutorials, product demos, lifestyle, minor news);
   - `SCARTA`: dropped when there is nothing to learn.

   The prompt bans invented facts, filler about the channel or the host, sponsors and jargon. It explains intermediate concepts inside the sentence and names the guests and who said what.
3. **Send.** Items are grouped into four sections (Geopolitics, Economy, Technology, Society), with a short opening summary and closing takeaways. The digest is sent as an HTML email via Gmail SMTP.
4. **Stay reliable.** A history file prevents the same item from being sent twice. A health check stops a degraded run (for example, every summary failed) instead of sending an empty email. Gemini calls fall back across models and respect free-tier rate limits.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # Gmail app password, Gemini and YouTube API keys
cp config.example.json config.json  # your newsletters and channels
python3 run_review.py --preview --now   # builds the HTML in output/ without sending
python3 run_review.py --send            # sends the digest
```

## Running it every day

- **On a Mac:** schedule `run_daily.sh` with launchd or cron. It waits for the network after sleep and logs to `logs/`.
- **Google Cloud:** `deploy/deploy_gcp.sh` deploys a Cloud Run Job with Cloud Scheduler at 08:30 Europe/Rome, keeping the history in a Cloud Storage bucket.
- **GitHub Actions:** `deploy/github-actions.yml` is an example workflow for a private repository. It needs the credentials and `config.json` as secrets, and an external scheduler for precise timing, because GitHub cron is best effort.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Structure

```
run_review.py            entry point: time window, fetch, summarise, health check, send
src/fetchers/            Gmail (IMAP) and YouTube fetchers
src/summarizer.py        Gemini prompts, model fallback, parsing
src/mailer.py            HTML and plain-text email
src/history_tracker.py   items already sent
deploy/                  Google Cloud and GitHub Actions
```
