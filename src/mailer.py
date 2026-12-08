import smtplib
import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Any, Optional, Union

from src.utils import format_date_italian, markdown_to_html

SECTION_ORDER = [
    "Geopolitica, Storia & Difesa",
    "Economia, Mercati & Politica",
    "Tecnologia, Scienza & IA",
    "Società, Cultura & Lavoro"
]


class ReviewMailer:
    def __init__(
        self,
        smtp_user: str,
        smtp_password: str,
        recipient_email: str,
        smtp_server: str = "smtp.gmail.com",
        smtp_port: int = 587
    ):
        self.smtp_user = smtp_user
        self.smtp_password = smtp_password.replace(" ", "") if smtp_password else ""
        self.recipient_email = recipient_email
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port

    def _build_sources_summary_list(self, ordered_items: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """
        Costruisce l'elenco ordinato delle fonti presenti nell'edizione
        con una singola riga di riassunto sul tema trattato.
        """
        sources_map: Dict[str, List[str]] = {}
        sources_order: List[str] = []
        for item in ordered_items:
            if item.get("tier") == "skip":
                continue
            src = (item.get("source") or "Fonte").strip()
            line = (item.get("brief") or item.get("topic") or "").strip().rstrip(".")
            if not line:
                continue
            if item.get("tier") == "brief":
                line = f"<em>[Spunto]</em> {line}"
            if src not in sources_map:
                sources_map[src] = []
                sources_order.append(src)
            if line not in sources_map[src]:
                sources_map[src].append(line)

        result = []
        for src in sources_order:
            combined_theme = "; ".join(sources_map[src])
            if combined_theme and not combined_theme.endswith("."):
                combined_theme += "."
            result.append({"source": src, "theme": combined_theme})
        return result

    def render_html(
        self,
        newsletters: List[Dict[str, Any]],
        audio_items: List[Dict[str, Any]],
        overview: Optional[Union[str, Dict[str, Any]]] = None,
        date_str: Optional[str] = None,
        closing_editorial: Optional[Union[str, Dict[str, Any]]] = None
    ) -> str:
        if not date_str:
            date_str = format_date_italian(datetime.datetime.now())

        raw_items = (newsletters or []) + (audio_items or [])
        all_items = [it for it in raw_items if it.get("tier") != "skip"]

        # Raggruppa gli articoli per sezione tematica
        grouped: Dict[str, List[Dict[str, Any]]] = {sec: [] for sec in SECTION_ORDER}
        for item in all_items:
            sec = item.get("section")
            if sec not in grouped:
                sec = SECTION_ORDER[-1]
            grouped[sec].append(item)

        ordered_items: List[Dict[str, Any]] = []
        for sec_name in SECTION_ORDER:
            sec_list = grouped.get(sec_name, [])
            full_in_sec = [it for it in sec_list if it.get("tier", "full") != "brief"]
            brief_in_sec = [it for it in sec_list if it.get("tier") == "brief"]
            ordered_items.extend(full_in_sec + brief_in_sec)

        # 1. Sintesi Iniziale: Elenco delle fonti presenti e una riga di riassunto sul tema
        sources_index_html = ""
        sources_summary = self._build_sources_summary_list(ordered_items)
        if sources_summary:
            rows_html = ""
            for idx, entry in enumerate(sources_summary):
                src_upper = entry["source"].upper()
                theme_html = markdown_to_html(entry["theme"])
                mb = "margin-bottom: 7px;" if idx < len(sources_summary) - 1 else "margin-bottom: 0;"
                rows_html += f"""
                <li style="{mb} font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 14.5px; line-height: 1.55; color: #333333;">
                    <strong style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.6px; color: #111111;">{src_upper}</strong> &mdash; {theme_html}
                </li>"""

            sources_index_html = f"""
        <!-- In questa edizione: Elenco Fonti e Riassunto sul Tema -->
        <section style="margin-bottom: 30px; padding: 16px 20px; background-color: #fafafa; border-top: 1px solid #111111; border-bottom: 1px solid #e5e5e5;">
            <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 11px; font-weight: 800; text-transform: uppercase; letter-spacing: 1.4px; color: #111111; margin-bottom: 10px;">
                Fonti in questa edizione
            </div>
            <ul style="margin: 0; padding: 0 0 0 16px;">
                {rows_html}
            </ul>
        </section>"""

        sections_html = ""
        if all_items:
            for sec_name in SECTION_ORDER:
                sec_items = grouped.get(sec_name, [])
                if not sec_items:
                    continue

                full_items = [it for it in sec_items if it.get("tier", "full") != "brief"]
                brief_items = [it for it in sec_items if it.get("tier") == "brief"]

                articles_html = ""
                for idx, art in enumerate(full_items):
                    source_upper = (art.get("source") or "FONTE").upper()
                    art_date = (art.get("date") or "").upper()
                    kicker = f"{source_upper} &middot; {art_date}" if art_date else source_upper

                    topic = markdown_to_html(art.get("topic") or "Approfondimento")
                    url = art.get("url") or ""
                    if url:
                        title_html = f'<a href="{url}" target="_blank" style="color: #111111; text-decoration: none; border-bottom: 1px solid #999999;">{topic}</a>'
                    else:
                        title_html = topic

                    guests_raw = (art.get("guests") or "").strip()
                    guests_html = ""
                    if guests_raw:
                        guests_html = f"""
                        <div style="margin: -4px 0 10px 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 13.5px; line-height: 1.45; color: #444444;">
                            <span style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.7px; color: #111111;">Ospiti:</span>
                            <em>{markdown_to_html(guests_raw)}</em>
                        </div>"""

                    body_html = markdown_to_html(art.get("paragraph") or "")
                    has_more_below = (idx < len(full_items) - 1) or bool(brief_items)
                    border_bottom = (
                        "border-bottom: 1px solid #e5e5e5; padding-bottom: 22px; margin-bottom: 22px;"
                        if has_more_below
                        else "padding-bottom: 6px; margin-bottom: 6px;"
                    )

                    articles_html += f"""
                    <article style="{border_bottom}">
                        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 11px; font-weight: 600; color: #666666; letter-spacing: 0.8px; text-transform: uppercase; margin-bottom: 6px;">
                            {kicker}
                        </div>
                        <h3 style="margin: 0 0 10px 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 20px; line-height: 1.35; font-weight: 700; color: #111111;">
                            {title_html}
                        </h3>{guests_html}
                        <p style="margin: 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 15.5px; line-height: 1.72; color: #222222; text-align: justify;">
                            {body_html}
                        </p>
                    </article>
                    """

                # Box compatto "In Breve & Spunti" in fondo alla sezione tematica
                brief_box_html = ""
                if brief_items:
                    brief_rows_html = ""
                    for b_idx, b_item in enumerate(brief_items):
                        b_src = (b_item.get("source") or "FONTE").upper()
                        b_date = (b_item.get("date") or "").upper()
                        b_kicker = f"{b_src} &middot; {b_date}" if b_date else b_src
                        b_topic = markdown_to_html(b_item.get("topic") or "Spunto")
                        b_url = b_item.get("url") or ""
                        if b_url:
                            b_title_html = f'<a href="{b_url}" target="_blank" style="color: #111111; text-decoration: none; border-bottom: 1px solid #999999;">{b_topic}</a>'
                        else:
                            b_title_html = b_topic

                        b_guests_raw = (b_item.get("guests") or "").strip()
                        b_guests_html = ""
                        if b_guests_raw:
                            b_guests_html = f"""
                            <div style="margin: 2px 0 6px 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 12.5px; color: #555555;">
                                <strong style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; font-size: 10px; text-transform: uppercase; letter-spacing: 0.6px; color: #222222;">Ospiti:</strong> <em>{markdown_to_html(b_guests_raw)}</em>
                            </div>"""

                        b_body_html = markdown_to_html(b_item.get("paragraph") or b_item.get("brief") or "")
                        b_sep = (
                            "border-bottom: 1px dashed #dcdcd6; padding-bottom: 12px; margin-bottom: 12px;"
                            if b_idx < len(brief_items) - 1
                            else "margin-bottom: 0;"
                        )
                        brief_rows_html += f"""
                        <div style="{b_sep}">
                            <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 10.5px; font-weight: 600; color: #666666; letter-spacing: 0.7px; text-transform: uppercase; margin-bottom: 3px;">
                                {b_kicker}
                            </div>
                            <div style="font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 16px; font-weight: 700; line-height: 1.35; color: #111111; margin-bottom: 5px;">
                                {b_title_html}
                            </div>{b_guests_html}
                            <p style="margin: 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 14.5px; line-height: 1.6; color: #333333; text-align: justify;">
                                {b_body_html}
                            </p>
                        </div>"""

                    brief_box_html = f"""
                    <div style="margin-top: 8px; padding: 14px 18px; background-color: #f9f9f7; border-left: 3px solid #111111; border-top: 1px solid #e5e5e5; border-bottom: 1px solid #e5e5e5;">
                        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 10.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 1.3px; color: #111111; margin-bottom: 10px;">
                            In Breve &amp; Spunti di Riflessione
                        </div>
                        {brief_rows_html}
                    </div>
                    """

                sections_html += f"""
                <section style="margin-bottom: 34px;">
                    <div style="border-top: 2px solid #111111; border-bottom: 1px solid #e5e5e5; padding: 8px 0; margin-bottom: 20px;">
                        <h2 style="margin: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 12px; font-weight: 800; text-transform: uppercase; letter-spacing: 1.5px; color: #111111;">
                            {sec_name}
                        </h2>
                    </div>
                    {articles_html}
                    {brief_box_html}
                </section>
                """
        else:
            sections_html = """
            <section style="padding: 24px 0; border-top: 1px solid #e5e5e5; border-bottom: 1px solid #e5e5e5; margin-bottom: 28px;">
                <p style="margin: 0; font-family: Georgia, serif; font-style: italic; font-size: 15px; line-height: 1.65; color: #555555;">
                    Nessuna nuova uscita rilevata nelle ultime 24 ore antecedenti le ore 08:30. Le newsletter e i canali YouTube monitorati non hanno diffuso nuove pubblicazioni o dirette streaming nella finestra temporale analizzata.
                </p>
            </section>
            """

        # Nota discreta a piè di pagina se una delle due macro-fonti (newsletter o video) non ha avuto uscite
        active_newsletters = [n for n in (newsletters or []) if n.get("tier") != "skip"]
        active_audio = [a for a in (audio_items or []) if a.get("tier") != "skip"]
        missing_notes = []
        if all_items and not active_newsletters:
            missing_notes.append("Nessuna nuova newsletter ricevuta nelle ultime 24 ore dalle testate iscritte.")
        if all_items and not active_audio:
            missing_notes.append("Nessun nuovo video o diretta streaming pubblicato nelle ultime 24 ore dai canali seguiti.")
        missing_note_html = ""
        if missing_notes:
            missing_note_html = f"""
            <div style="border-top: 1px solid #e5e5e5; padding-top: 14px; margin-top: 10px; font-family: Georgia, serif; font-style: italic; font-size: 13px; color: #666666;">
                Nota: {" ".join(missing_notes)}
            </div>
            """

        # 2. Editoriale Finale di Chiusura & Key Takeaways
        editorial_data = closing_editorial if closing_editorial is not None else overview
        editorial_text = ""
        takeaways_list: List[str] = []
        if isinstance(editorial_data, dict):
            editorial_text = editorial_data.get("editorial") or ""
            takeaways_list = editorial_data.get("takeaways") or []
        elif isinstance(editorial_data, str):
            editorial_text = editorial_data

        closing_editorial_html = ""
        if all_items and (editorial_text or takeaways_list):
            ed_paragraph_html = ""
            if editorial_text:
                ed_paragraph_html = f"""
                <p style="margin: 0 0 {"16px" if takeaways_list else "0"} 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-style: italic; font-size: 15.5px; line-height: 1.7; color: #222222; text-align: justify;">
                    {markdown_to_html(editorial_text)}
                </p>"""

            takeaways_html = ""
            if takeaways_list:
                tk_items_html = ""
                for idx, tk in enumerate(takeaways_list):
                    mb = "margin-bottom: 8px;" if idx < len(takeaways_list) - 1 else "margin-bottom: 0;"
                    tk_items_html += f"""
                    <li style="{mb} font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 14.5px; line-height: 1.62; color: #222222;">
                        {markdown_to_html(tk)}
                    </li>"""
                border_top = "border-top: 1px solid #dcdcd6; padding-top: 14px;" if editorial_text else ""
                takeaways_html = f"""
                <div style="{border_top}">
                    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 1.2px; color: #555555; margin-bottom: 8px;">
                        Key Takeaways &amp; Spunti di Riflessione
                    </div>
                    <ul style="margin: 0; padding: 0 0 0 18px;">
                        {tk_items_html}
                    </ul>
                </div>"""

            closing_editorial_html = f"""
            <!-- Editoriale Finale & Key Takeaways -->
            <section style="margin-top: 34px; padding: 22px 24px; background-color: #f8f8f6; border-top: 3px double #111111; border-bottom: 1px solid #111111;">
                <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 12px; font-weight: 800; text-transform: uppercase; letter-spacing: 1.5px; color: #111111; margin-bottom: 12px;">
                    Editoriale di Chiusura
                </div>
                {ed_paragraph_html}
                {takeaways_html}
            </section>"""

        return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Rassegna Stampa &ndash; {date_str}</title>
</head>
<body style="margin: 0; padding: 0; background-color: #ffffff; color: #111111; -webkit-font-smoothing: antialiased;">

    <div style="max-width: 680px; margin: 0 auto; padding: 28px 20px 40px 20px; background-color: #ffffff;">

        <!-- Testata Essenziale -->
        <header style="text-align: center; border-bottom: 3px double #111111; padding-bottom: 16px; margin-bottom: 22px;">
            <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 1.5px; color: #666666; margin-bottom: 8px;">
                {date_str}
            </div>
            <h1 style="margin: 0; font-family: Georgia, Cambria, 'Times New Roman', Times, serif; font-size: 34px; font-weight: 700; letter-spacing: -0.5px; text-transform: uppercase; color: #111111;">
                Rassegna Stampa
            </h1>
        </header>
{sources_index_html}
        <!-- Sezioni Tematiche -->
        <main>
            {sections_html}
            {missing_note_html}
            {closing_editorial_html}
        </main>

        <!-- Colophon minimale -->
        <footer style="border-top: 1px solid #111111; padding-top: 16px; margin-top: 32px; text-align: center; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; font-size: 11px; color: #777777;">
            Edizione delle ore 08:30 &middot; {self.recipient_email}
        </footer>

    </div>

</body>
</html>"""

    def send_email(
        self,
        newsletters_or_html: Any,
        audio_items_or_subject: Any = None,
        overview: Optional[Union[str, Dict[str, Any]]] = None,
        date_str: Optional[str] = None
    ) -> bool:
        if not self.smtp_user or not self.smtp_password:
            print("[ReviewMailer] Credenziali SMTP non fornite.")
            return False

        if isinstance(newsletters_or_html, str):
            html_body = newsletters_or_html
            subject = str(audio_items_or_subject) if audio_items_or_subject else "Rassegna Stampa Quotidiana"
            plain_text = "Rassegna Stampa Quotidiana inviata in formato HTML."
        else:
            newsletters = [n for n in (newsletters_or_html or []) if n.get("tier") != "skip"]
            audio_items = [a for a in (audio_items_or_subject or []) if a.get("tier") != "skip"]
            if not date_str:
                date_str = format_date_italian(datetime.datetime.now())

            subject = f"Rassegna Stampa – {date_str}"
            html_body = self.render_html(newsletters, audio_items, overview, date_str)

            all_items = newsletters + audio_items
            sources_summary = self._build_sources_summary_list(all_items)
            text_lines = [
                f"RASSEGNA STAMPA – {date_str.upper()}",
                "",
                "FONTI IN QUESTA EDIZIONE:"
            ]
            for entry in sources_summary:
                clean_theme = entry["theme"].replace("<em>[Spunto]</em>", "[Spunto]")
                text_lines.append(f"- {entry['source']}: {clean_theme}")
            text_lines.append("")

            for it in all_items:
                tier_label = " [IN BREVE & SPUNTO]" if it.get("tier") == "brief" else ""
                text_lines.append(f"\n[{it.get('section', '').upper()}{tier_label}] {it.get('source')} · {it.get('date', '')}")
                text_lines.append(f"{it.get('topic')}")
                if it.get("guests"):
                    text_lines.append(f"Ospiti: {it.get('guests')}")
                text_lines.append(it.get("paragraph", ""))
                if it.get("url"):
                    text_lines.append(f"Link: {it.get('url')}")

            if isinstance(overview, dict):
                ed_text = overview.get("editorial", "")
                tks = overview.get("takeaways", [])
                if ed_text or tks:
                    text_lines.append("\n\n=== EDITORIALE DI CHIUSURA & KEY TAKEAWAYS ===")
                    if ed_text:
                        text_lines.append(ed_text)
                    for tk in tks:
                        text_lines.append(f"• {tk}")
            elif isinstance(overview, str) and overview:
                text_lines.append("\n\n=== EDITORIALE DI CHIUSURA ===")
                text_lines.append(overview)

            plain_text = "\n".join(text_lines)

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"Rassegna Stampa <{self.smtp_user}>"
        msg["To"] = self.recipient_email

        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            print(f"[ReviewMailer] Connessione a {self.smtp_server}:{self.smtp_port}...")
            server = smtplib.SMTP(self.smtp_server, self.smtp_port, timeout=20)
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(self.smtp_user, self.smtp_password)
            server.sendmail(self.smtp_user, [self.recipient_email], msg.as_string())
            server.quit()
            print(f"[ReviewMailer] Email inviata con successo a {self.recipient_email}!")
            return True
        except Exception as e:
            print(f"[ReviewMailer] Errore durante l'invio dell'email: {e}")
            return False
