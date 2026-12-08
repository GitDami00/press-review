import os
import re
import email
import email.message
import imaplib
import datetime
from email.header import decode_header
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from bs4 import BeautifulSoup


class GmailFetcher:
    def __init__(
        self,
        email_address: str,
        app_password: str,
        newsletters: List[Dict[str, Any]],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        imap_host: str = "imap.gmail.com",
        imap_port: int = 993
    ):
        self.email_address = email_address
        self.app_password = app_password.replace(" ", "") if app_password else ""
        self.newsletters = newsletters
        self.start_time = start_time
        self.end_time = end_time
        self.imap_host = imap_host
        self.imap_port = imap_port
        self.error: Optional[str] = None

    def get_fetch_health(self) -> Dict[str, Any]:
        return {
            "has_error": bool(self.error),
            "error": self.error
        }

    def _decode_mime_header(self, header_value: Optional[str]) -> str:
        if not header_value:
            return ""
        decoded_fragments = decode_header(header_value)
        result = []
        for text, encoding in decoded_fragments:
            if isinstance(text, bytes):
                try:
                    result.append(text.decode(encoding or "utf-8", errors="ignore"))
                except Exception:
                    result.append(text.decode("latin-1", errors="ignore"))
            else:
                result.append(str(text))
        return "".join(result)

    def _extract_clean_text(self, msg: email.message.Message) -> str:
        html_content = ""
        plain_content = ""

        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition", ""))

                if "attachment" in content_disposition:
                    continue

                payload = part.get_payload(decode=True)
                if not payload:
                    continue

                charset = part.get_content_charset() or "utf-8"
                try:
                    text = payload.decode(charset, errors="ignore")
                except Exception:
                    text = payload.decode("latin-1", errors="ignore")

                if content_type == "text/html":
                    html_content += "\n" + text
                elif content_type == "text/plain":
                    plain_content += "\n" + text
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                try:
                    text = payload.decode(charset, errors="ignore")
                except Exception:
                    text = payload.decode("latin-1", errors="ignore")

                if msg.get_content_type() == "text/html":
                    html_content = text
                else:
                    plain_content = text

        if html_content:
            soup = BeautifulSoup(html_content, "html.parser")
            for tag in soup(["script", "style", "head", "title", "meta", "noscript", "svg"]):
                tag.decompose()

            # Preserva i link editoriali significativi in formato Markdown [testo](url)
            skip_link_patterns = [
                "unsubscribe", "disiscriviti", "preferences", "privacy", "browser",
                "instagram.com", "facebook.com", "linkedin.com", "tiktok.com",
                "twitter.com", "x.com", "mailto:", "javascript:", "login", "account",
                "view online", "sign up", "subscribe", "upgrade to paid",
                "read in app", "register now", "get started", "click to share",
                "referral", "mbadid="
            ]
            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"].strip()
                label = a_tag.get_text(" ", strip=True)
                if (
                    href.startswith(("http://", "https://"))
                    and len(label) > 3
                    and len(href) < 350
                    and not any(pat in href.lower() or pat in label.lower() for pat in skip_link_patterns)
                ):
                    a_tag.replace_with(f" [{label}]({href}) ")

            cleaned_text = soup.get_text(separator="\n")
        else:
            cleaned_text = plain_content

        # Pulisci caratteri invisibili, zero-width space e preheader noise
        cleaned_text = re.sub(r'[\u200b-\u200f\ufeff\u00ad\u2060]', '', cleaned_text)
        cleaned_text = cleaned_text.replace('\xa0', ' ')

        exact_noise_lines = {
            "view online", "read in app", "upgrade to paid", "subscribe",
            "unsubscribe", "sign up", "forward this email", "advertisement",
            "disiscriviti", "leggila nell'app", "leggi nell'app"
        }
        lines = [
            line.strip()
            for line in cleaned_text.splitlines()
            if line.strip() and len(line.strip()) > 3 and line.strip().lower() not in exact_noise_lines
        ]
        full_text = "\n".join(lines)
        return full_text[:25000]

    def fetch_all_recent_newsletters(self) -> List[Dict[str, Any]]:
        if not self.email_address or not self.app_password:
            print("[GmailFetcher] Credenziali non configurate in .env.")
            return []

        try:
            mail = imaplib.IMAP4_SSL(self.imap_host, self.imap_port)
            mail.login(self.email_address, self.app_password)
            
            # Cerca preferibilmente in Tutti i Messaggi (All Mail) per includere newsletter archiviate, lette o etichettate
            selected = False
            for box in ['"[Gmail]/Tutti i messaggi"', '"[Gmail]/All Mail"', "INBOX"]:
                try:
                    res, _ = mail.select(box, readonly=True)
                    if res == "OK":
                        selected = True
                        break
                except Exception:
                    continue
            if not selected:
                mail.select("INBOX", readonly=True)
        except Exception as e:
            self.error = f"Errore IMAP: {e}"
            print(f"[GmailFetcher] Errore di autenticazione/connessione IMAP: {e}")
            return []

        found_newsletters = []
        # Ricerca IMAP allargata per data per non perdere messaggi con fuso orario diverso
        since_date_str = (self.start_time - datetime.timedelta(days=1)).strftime("%d-%b-%Y")

        for nl_config in self.newsletters:
            sender = nl_config.get("sender")
            nl_name = nl_config.get("name", sender)
            subject_filter = nl_config.get("subject_filter", "").strip().lower()

            search_criterion = f'(FROM "{sender}" SINCE "{since_date_str}")'
            try:
                status, response = mail.search(None, search_criterion)
                if status != "OK" or not response[0]:
                    status, response = mail.search(None, f'FROM "{sender}"')

                if status != "OK" or not response[0]:
                    continue

                msg_ids = response[0].split()
                seen_subjects_in_run = set()
                # Analizza gli ultimi 10 messaggi per trovare tutte le edizioni valide della finestra
                for msg_id in reversed(msg_ids[-10:]):
                    res_status, msg_data = mail.fetch(msg_id, "(RFC822)")
                    if res_status != "OK" or not msg_data or not msg_data[0]:
                        continue

                    raw_email = msg_data[0][1]
                    msg = email.message_from_bytes(raw_email)
                    subject = self._decode_mime_header(msg.get("Subject", "")).strip()
                    date_header = msg.get("Date", "")
                    sender_header = self._decode_mime_header(msg.get("From", ""))

                    if subject_filter and (subject_filter not in subject.lower() and subject_filter not in sender_header.lower()):
                        continue

                    if subject.lower() in seen_subjects_in_run:
                        continue

                    # Controllo temporale rispetto alla finestra analizzata
                    try:
                        email_dt = parsedate_to_datetime(date_header)
                        if email_dt.tzinfo is None:
                            email_dt = email_dt.replace(tzinfo=datetime.timezone.utc)
                    except Exception:
                        email_dt = self.end_time # fallback se parse fallisce

                    # Tolleranza di 30 min agli estremi della finestra
                    if email_dt < (self.start_time - datetime.timedelta(minutes=30)) or email_dt > (self.end_time + datetime.timedelta(minutes=30)):
                        continue

                    body_text = self._extract_clean_text(msg)
                    if len(body_text) < 50:
                        continue

                    seen_subjects_in_run.add(subject.lower())
                    found_newsletters.append({
                        "id": nl_config.get("id"),
                        "name": nl_name,
                        "subject": subject,
                        "sender": sender_header,
                        "date": date_header,
                        "content": body_text
                    })
                    print(f"-> Newsletter trovata: [{nl_name}] {subject} ({email_dt.strftime('%d/%m %H:%M')})")

            except Exception as e:
                print(f"[{nl_name}] Errore recupero email: {e}")

        try:
            mail.close()
            mail.logout()
        except Exception:
            pass

        return found_newsletters
