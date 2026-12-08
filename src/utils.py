import re
import datetime
from email.utils import parsedate_to_datetime
from typing import Optional, Union

MESI_IT = [
    "", "Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno",
    "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"
]


def format_date_italian(raw_date: Optional[Union[str, datetime.datetime]], include_time: bool = False) -> str:
    """Formatta qualsiasi data (ISO, RFC o datetime) in italiano (es. '30 Ottobre 2026')."""
    if not raw_date:
        return ""
    dt = None
    if isinstance(raw_date, datetime.datetime):
        dt = raw_date
    elif isinstance(raw_date, str):
        try:
            clean_str = raw_date.replace("Z", "+00:00")
            dt = datetime.datetime.fromisoformat(clean_str)
        except Exception:
            try:
                dt = parsedate_to_datetime(raw_date)
            except Exception:
                pass

    if not dt:
        return str(raw_date)[:16]

    dt_local = dt.astimezone()
    base_date = f"{dt_local.day} {MESI_IT[dt_local.month]} {dt_local.year}"
    if include_time:
        return f"{base_date}, {dt_local.strftime('%H:%M')}"
    return base_date


def markdown_to_html(text: str) -> str:
    """Converte la formattazione Markdown (grassetti, corsivi, link) in HTML pulito per l'email."""
    if not text:
        return ""

    # 1. Converti link Markdown [testo](url) in <a href="url">testo</a>
    def _replace_link(match):
        label = match.group(1).strip()
        url = match.group(2).strip()
        if url.startswith(("http://", "https://")):
            return f'<a href="{url}" target="_blank" style="color: #111111; text-decoration: underline; text-underline-offset: 2px;">{label}</a>'
        return label

    html = re.sub(r'\[([^\]]+)\]\((https?://[^\s\)]+)\)', _replace_link, text)

    # 2. Converti ***testo*** in <strong><em>testo</em></strong>
    html = re.sub(r'\*\*\*(.+?)\*\*\*', r'<strong><em>\1</em></strong>', html)

    # 3. Converti **testo** in <strong>testo</strong>
    html = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', html)

    # 4. Converti *testo* in <em>testo</em>
    html = re.sub(r'\*([^\*\n]+?)\*', r'<em>\1</em>', html)

    return html
