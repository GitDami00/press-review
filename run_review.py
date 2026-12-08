#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import json
import argparse
import datetime
from pathlib import Path
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, List, Dict, Any, Tuple
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from src.fetchers.youtube_fetcher import YouTubeFetcher
from src.fetchers.gmail_fetcher import GmailFetcher
from src.summarizer import ContentSummarizer
from src.mailer import ReviewMailer
from src.history_tracker import HistoryTracker
from src.utils import format_date_italian


def get_time_window(use_now: bool = False, hours: int = 24, target_hour: int = 8, target_minute: int = 30):
    """
    Calcola l'intervallo temporale delle 24 ore antecedenti le ore 08:30,
    con tolleranza anti-buco per avvii anticipati o ritardati dello scheduler Cloud.
    """
    now = datetime.datetime.now().astimezone()
    if use_now:
        end_time = now
        start_time = end_time - datetime.timedelta(hours=hours)
        return start_time, end_time

    target_time = now.replace(hour=target_hour, minute=target_minute, second=0, microsecond=0)
    if 6 <= now.hour < target_hour or (now.hour == target_hour and now.minute < target_minute):
        end_time = target_time
        ref_target = target_time
    elif now < target_time:
        ref_target = target_time - datetime.timedelta(days=1)
        end_time = ref_target
    else:
        ref_target = target_time
        end_time = max(now, target_time) if now.hour <= 11 else target_time

    start_time = ref_target - datetime.timedelta(hours=hours, minutes=30)
    return start_time, end_time


def _make_newsletter_history_ids(nl: dict) -> Tuple[str, str]:
    """
    Restituisce (new_id_with_date, legacy_id_without_date) per evitare collisioni
    tra edizioni di settimane diverse con lo stesso oggetto.
    """
    nl_key = nl.get("id", "nl")
    subj = (nl.get("subject") or "").strip()
    legacy_id = f"nl_{nl_key}_{subj}"
    raw_date = nl.get("date", "")
    date_tag = ""
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            date_tag = dt.strftime("%Y%m%d")
        except Exception:
            date_tag = ""
    if date_tag:
        return f"nl_{nl_key}_{date_tag}_{subj[:60]}", legacy_id
    return legacy_id, legacy_id


def validate_quality_gate(
    yt_fetcher: YouTubeFetcher,
    gmail_fetcher: Optional[GmailFetcher],
    audio_items_filtered: list,
    newsletters_filtered: list,
    summarized_audio: list,
    summarized_newsletters: list,
    target_date: datetime.datetime,
    audio_items_raw: Optional[list] = None
) -> Tuple[bool, List[str]]:
    """
    Quality Gate Pre-Invio: verifica l'integrità e la completezza della rassegna stampa.
    Blocca l'invio SMTP e il salvataggio della cronologia se la rassegna è mutilata,
    vuota o affetta da errori critici di recupero fonti.
    """
    reasons = []

    # 1. Controllo Salute YouTube Fetcher
    yt_health = yt_fetcher.get_fetch_health()
    raw_audio_count = len(audio_items_raw) if audio_items_raw is not None else len(audio_items_filtered)
    if yt_health.get("is_fatal"):
        err_details = ", ".join(f"{ch}: {err}" for ch, err in yt_health.get("error_channels", {}).items())
        reasons.append(f"Fallimento sistematico YouTube su {len(yt_health.get('error_channels', {}))} canali: {err_details}")
    elif yt_health.get("has_errors") and raw_audio_count == 0:
        err_details = ", ".join(f"{ch}: {err}" for ch, err in yt_health.get("error_channels", {}).items())
        reasons.append(f"YouTube ha restituito 0 video ma ci sono errori di recupero non risolti ({err_details})")

    # 2. Controllo Salute Gmail Fetcher
    if gmail_fetcher:
        gm_health = gmail_fetcher.get_fetch_health()
        if gm_health.get("has_error"):
            reasons.append(f"Fallimento recupero Gmail/IMAP: {gm_health.get('error')}")

    # 3. Controllo completezza contenuti sintetizzati
    valid_items = summarized_audio + summarized_newsletters
    total_valid = len(valid_items)
    if total_valid == 0:
        reasons.append("Nessun contenuto valido presente per la rassegna di oggi (zero articoli e zero spunti).")

    # Nei giorni feriali (lunedì-venerdì) ci si aspetta completezza; se ci sono errori attivi e contenuti insufficienti, blocca
    is_weekday = target_date.weekday() < 5
    if is_weekday and total_valid < 2 and (yt_health.get("has_errors") or (gmail_fetcher and gmail_fetcher.get_fetch_health().get("has_error"))):
        reasons.append(f"Completezza insufficiente per un giorno feriale ({total_valid} contenuti trovati con errori attivi sulle fonti).")

    # 4. Controllo integrità del testo sintetizzato (allineato allo schema di ContentSummarizer)
    fallback_count = 0
    unhealthy_count = 0
    for item in valid_items:
        text = (item.get("paragraph") or item.get("summary") or "").strip()
        title = (item.get("topic") or item.get("title") or "").strip()
        source = (item.get("source") or item.get("source_name") or "Fonte sconosciuta").strip()
        is_fb = bool(item.get("is_fallback"))
        is_deg = bool(item.get("is_degraded"))
        if is_fb:
            fallback_count += 1
        if is_fb or is_deg:
            unhealthy_count += 1
        if len(text) < 30 or not title:
            reasons.append(f"Contenuto malformato o sintesi vuota per: '{source} — {title or 'Senza titolo'}'")

    if total_valid > 0 and fallback_count == total_valid:
        reasons.append(f"Sintesi AI fallita su tutti i {total_valid} contenuti (solo estratti grezzi di fallback).")
    elif total_valid > 0 and unhealthy_count == total_valid:
        reasons.append(
            f"Sintesi degradata su tutti i {total_valid} contenuti (nessuna trascrizione o analisi multimodale riuscita)."
        )

    is_valid = len(reasons) == 0
    return is_valid, reasons


def main():
    parser = argparse.ArgumentParser(description="Rassegna Stampa Quotidiana Automatizzata (Edizione ore 08:30)")
    parser.add_argument("--preview", action="store_true", help="Genera l'anteprima HTML senza inviare l'email")
    parser.add_argument("--send", action="store_true", help="Invia l'email via SMTP al destinatario configurato")
    parser.add_argument("--now", action="store_true", help="Usa le ultime 24h dall'orario corrente anziché dalle 08:30")
    parser.add_argument("--ignore-history", action="store_true", help="Ignora la cronologia per test di reinvio")
    args = parser.parse_args()

    # Carica configurazione e credenziali
    load_dotenv(BASE_DIR / ".env")
    config_file = BASE_DIR / "config.json"
    if not config_file.exists():
        print(f"Errore: File {config_file} non trovato.")
        sys.exit(1)

    with open(config_file, "r", encoding="utf-8") as f:
        config = json.load(f)

    tracker = HistoryTracker(BASE_DIR / "data" / "history.json")

    recipient = os.getenv("RECIPIENT_EMAIL") or config.get("recipient_email", "")
    gmail_user = os.getenv("GMAIL_ADDRESS", recipient)
    gmail_pwd = os.getenv("GMAIL_APP_PASSWORD", "")
    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", 587))
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    youtube_api_key = os.getenv("YOUTUBE_API_KEY", "")

    start_time, end_time = get_time_window(use_now=args.now)
    print(f"=== Avvio Rassegna Stampa Quotidiana ===")
    print(f"Destinatario: {recipient}")
    print(f"Finestra temporale analizzata: da {start_time.strftime('%d/%m/%Y %H:%M')} a {end_time.strftime('%d/%m/%Y %H:%M')}")

    # 1. Recupero Interventi Audio dai canali YouTube
    print("\n[1/3] Recupero interventi audio dai canali YouTube...")
    yt_fetcher = YouTubeFetcher(
        config.get("youtube_channels", []),
        start_time=start_time,
        end_time=end_time,
        filters=config.get("filters", {}),
        api_key=youtube_api_key
    )
    audio_items_raw = yt_fetcher.fetch_all_recent_audio()

    # Filtro anti-doppioni con cronologia
    audio_items_filtered = []
    for item in audio_items_raw:
        item_id = f"yt_{item.get('channel_handle')}_{item.get('video_id')}"
        if not args.ignore_history and tracker.is_seen(item_id):
            print(f"-> Già inviato nei giorni precedenti (saltato): {item.get('channel_name')} ({item.get('raw_title')[:35]}...)")
            continue
        audio_items_filtered.append(item)

    print(f"-> Interventi audio/live inediti da sintetizzare: {len(audio_items_filtered)}")

    # 2. Recupero Newsletter da Gmail
    print("\n[2/3] Recupero newsletter da Gmail...")
    newsletters_filtered = []
    gmail_fetcher = None
    if gmail_pwd:
        gmail_fetcher = GmailFetcher(
            email_address=gmail_user,
            app_password=gmail_pwd,
            newsletters=config.get("newsletters", []),
            start_time=start_time,
            end_time=end_time
        )
        newsletters_raw = gmail_fetcher.fetch_all_recent_newsletters()
        for nl in newsletters_raw:
            nl_id, legacy_id = _make_newsletter_history_ids(nl)
            if not args.ignore_history and (tracker.is_seen(nl_id) or tracker.is_seen(legacy_id)):
                print(f"-> Newsletter già inviata nei giorni precedenti (saltata): {nl.get('name')}")
                continue
            newsletters_filtered.append(nl)
        print(f"-> Newsletter inedite da sintetizzare: {len(newsletters_filtered)}")
    else:
        print("[Attenzione] GMAIL_APP_PASSWORD mancante in .env.")

    # 3. Sintesi dei Contenuti (concorrenza controllata max_workers=2 contro rate-limit 429)
    print("\n[3/3] Generazione sintesi (Articoli Completi + Spunti In Breve)...")
    summarizer = ContentSummarizer(api_key=gemini_key)

    def _sum_nl(nl):
        print(f"  - Sintesi newsletter: {nl.get('name')}", flush=True)
        return summarizer.summarize_newsletter(nl)

    def _sum_audio(audio_item):
        creator = audio_item.get("channel_name")
        print(f"  - Sintesi intervento audio: {creator} ({audio_item.get('raw_title', '')[:40]}...)", flush=True)
        return summarizer.summarize_audio_content(audio_item)

    with ThreadPoolExecutor(max_workers=1) as executor:
        nl_futures = [executor.submit(_sum_nl, nl) for nl in newsletters_filtered]
        audio_futures = [executor.submit(_sum_audio, item) for item in audio_items_filtered]

        summarized_newsletters_raw = [fut.result() for fut in nl_futures]
        summarized_audio_raw = [fut.result() for fut in audio_futures]

    for nl in newsletters_filtered:
        nl_id, _ = _make_newsletter_history_ids(nl)
        tracker.mark_seen(nl_id, nl.get("subject", ""))
    for audio_item in audio_items_filtered:
        tracker.mark_seen(f"yt_{audio_item.get('channel_handle')}_{audio_item.get('video_id')}", audio_item.get("channel_name", ""))

    summarized_newsletters = [it for it in summarized_newsletters_raw if it.get("tier") != "skip"]
    summarized_audio = [it for it in summarized_audio_raw if it.get("tier") != "skip"]
    skipped_count = (len(summarized_newsletters_raw) - len(summarized_newsletters)) + (len(summarized_audio_raw) - len(summarized_audio))
    if skipped_count:
        print(f"  - Contenuti scartati (zero spunti informativi): {skipped_count}")

    # Editoriale finale di chiusura con i Key Takeaways di giornata
    all_summarized = summarized_newsletters + summarized_audio
    print("  - Generazione editoriale finale e Key Takeaways di giornata...")
    closing_editorial = summarizer.generate_closing_editorial(all_summarized)

    # 4. Generazione HTML e Recapito
    mailer = ReviewMailer(
        smtp_user=gmail_user,
        smtp_password=gmail_pwd,
        recipient_email=recipient,
        smtp_server=smtp_server,
        smtp_port=smtp_port
    )

    today_str = format_date_italian(end_time)
    html_output = mailer.render_html(
        overview=closing_editorial,
        newsletters=summarized_newsletters,
        audio_items=summarized_audio,
        date_str=today_str,
        closing_editorial=closing_editorial
    )

    output_dir = BASE_DIR / "output"
    output_dir.mkdir(exist_ok=True)
    today_code = end_time.strftime("%Y%m%d")
    preview_file = output_dir / f"rassegna_{today_code}.html"

    # 4. Validazione di Sicurezza Pre-Invio (Quality Gate)
    is_valid, blocking_reasons = validate_quality_gate(
        yt_fetcher=yt_fetcher,
        gmail_fetcher=gmail_fetcher,
        audio_items_filtered=audio_items_filtered,
        newsletters_filtered=newsletters_filtered,
        summarized_audio=summarized_audio,
        summarized_newsletters=summarized_newsletters,
        target_date=end_time,
        audio_items_raw=audio_items_raw
    )

    if not is_valid:
        print("\n" + "=" * 65)
        print("❌ QUALITY GATE: Rilevate anomalie di integrità o incompletezza:")
        for r in blocking_reasons:
            print(f"  • {r}")
        if args.send:
            print("-> INVIO SMTP BLOCCATO: l'email non parte finché le fonti non sono integre.")
            print("   (La cronologia history.json e l'archivio non sono stati modificati)")
            print("=" * 65 + "\n")
            return 1
        else:
            print("-> [Anteprima] File generato per ispezione ma invio bloccato in produzione.")
            print("=" * 65 + "\n")

    # In modalità --send salva l'archivio HTML e history.json solo dopo l'effettivo invio SMTP,
    # così il paracadute delle 08:52 su GitHub Actions può ritentare in caso di errore temporaneo SMTP
    if args.send:
        sent = mailer.send_email(summarized_newsletters, summarized_audio, closing_editorial, today_str)
        if sent:
            with open(preview_file, "w", encoding="utf-8") as f:
                f.write(html_output)
            tracker.save()
            print(f"-> Archivio HTML generato: {preview_file}")
            print("-> Email inviata con successo via SMTP e cronologia aggiornata!")
        else:
            print("-> ERRORE CRITICO: Invio SMTP fallito.")
            return 1
    else:
        with open(preview_file, "w", encoding="utf-8") as f:
            f.write(html_output)
        print(f"\n-> Archivio HTML generato: {preview_file}")
        print("-> Modalità Anteprima: email salvata localmente senza invio SMTP.")

    print("\n=== Rassegna Stampa Conclusa con Successo ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
