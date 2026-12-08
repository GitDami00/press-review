import datetime
import json
import sys
import unittest
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PRESS_DIR = Path(__file__).resolve().parent.parent
if str(PRESS_DIR) not in sys.path:
    sys.path.insert(0, str(PRESS_DIR))

import run_review
from src.fetchers.gmail_fetcher import GmailFetcher
from src.summarizer import ContentSummarizer


class DummyYouTubeFetcher:
    def __init__(self, has_errors=False, is_fatal=False):
        self._health = {
            "total_channels": 8,
            "error_channels": {"TestCh": "err"} if has_errors else {},
            "has_errors": has_errors,
            "is_fatal": is_fatal,
        }

    def get_fetch_health(self):
        return self._health


class DummyGmailFetcher:
    def __init__(self, has_error=False):
        self._health = {"has_error": has_error, "error": "IMAP err" if has_error else None}

    def get_fetch_health(self):
        return self._health


class TestPressReview(unittest.TestCase):
    def test_extract_clean_model_text_joins_multipart_without_splitting_lines(self):
        summarizer = ContentSummarizer(api_key="")
        parts = [
            SimpleNamespace(text="Pensiero interno da ignorare", thought=True),
            SimpleNamespace(
                text="FORMATO: COMPLETO\nSEZIONE: Geopolitica, Storia & Difesa\nOSPITI: Anna Bianchi (analista)\nARGOMENTO: Europa, Stati ",
                thought=False,
            ),
            SimpleNamespace(
                text="Uniti e crisi in Medio Oriente\nSINTESI_TEMA: Analisi degli equilibri globali.\nPARAGRAFO: Il paragrafo inizia qui con dati concreti e analisi chiara degli eventi descritti.",
                thought=False,
            ),
        ]
        response = SimpleNamespace(
            candidates=[SimpleNamespace(content=SimpleNamespace(parts=parts))],
            text="",
        )

        cleaned = summarizer._extract_clean_model_text(response)
        parsed = summarizer._parse_discursive_response(cleaned, "Example Channel", "Fallback Title")

        self.assertNotIn("Pensiero interno", cleaned)
        self.assertEqual(parsed["topic"], "Europa, Stati Uniti e crisi in Medio Oriente")
        self.assertFalse(parsed["is_degraded"])
        self.assertFalse(parsed["is_fallback"])
        self.assertIn("Il paragrafo inizia qui", parsed["paragraph"])

    def test_parse_discursive_response_ignores_tiny_topic_fragments(self):
        summarizer = ContentSummarizer(api_key="")
        raw = (
            "FORMATO: COMPLETO\n"
            "SEZIONE: Economia, Mercati & Politica\n"
            "OSPITI: NESSUNO\n"
            "ARGOMENTO: UE\n"
            "SINTESI_TEMA: Breve riga valida.\n"
            "PARAGRAFO: Contenuto completo dell'articolo con oltre quaranta caratteri di testo giornalistico."
        )
        parsed = summarizer._parse_discursive_response(raw, "DealBook", "Titolo Originale Completo")
        self.assertEqual(parsed["topic"], "Titolo Originale Completo")

    def test_multimodal_tries_all_candidate_models_past_first_two(self):
        summarizer = ContentSummarizer(api_key="fake-key")
        summarizer.candidate_models = [
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.8-flash",
        ]

        called_models = []

        def fake_generate_content(model, contents):
            called_models.append(model)
            if model == "gemini-3.5-flash":
                raise RuntimeError("503 UNAVAILABLE")
            if model == "gemini-3.8-flash":
                raise RuntimeError("404 NOT_FOUND")
            if model == "gemini-3.5-flash-lite":
                return SimpleNamespace(
                    candidates=[
                        SimpleNamespace(
                            content=SimpleNamespace(
                                parts=[
                                    SimpleNamespace(
                                        text=(
                                            "FORMATO: COMPLETO\n"
                                            "SEZIONE: Geopolitica, Storia & Difesa\n"
                                            "OSPITI: Anna Bianchi (analista)\n"
                                            "ARGOMENTO: Israele, midterm USA e Stretto di Hormuz\n"
                                            "SINTESI_TEMA: Quadro su Israele, Congresso americano e Golfo.\n"
                                            "PARAGRAFO: Analisi dettagliata di ciò che emerge dal video multimodale con almeno sessanta caratteri completi."
                                        ),
                                        thought=False,
                                    )
                                ]
                            )
                        )
                    ]
                )
            raise AssertionError("Unexpected model call")

        summarizer.client = SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate_content)
        )

        with patch("src.summarizer.time.sleep", return_value=None):
            res = summarizer._generate_multimodal_with_retry(
                "https://www.youtube.com/watch?v=KA91uqSPsJI",
                "Analizza il video",
            )

        self.assertIsNotNone(res)
        self.assertIn("gemini-3.5-flash-lite", called_models)
        self.assertEqual(called_models[:3], [
            "gemini-3.5-flash",
            "gemini-3.5-flash",
            "gemini-3.8-flash",
        ])

    def test_multimodal_falls_back_without_video_metadata_on_400(self):
        summarizer = ContentSummarizer(api_key="fake-key")
        summarizer.candidate_models = ["gemini-3.5-flash"]

        build_flags = []

        def fake_build(video_url, use_video_metadata=True):
            build_flags.append(use_video_metadata)
            return f"part(meta={use_video_metadata})"

        def fake_generate_content(model, contents):
            if contents[0] == "part(meta=True)":
                raise RuntimeError("400 INVALID_ARGUMENT: video_metadata not supported")
            return SimpleNamespace(
                candidates=[
                    SimpleNamespace(
                        content=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    text=(
                                        "FORMATO: COMPLETO\n"
                                        "SEZIONE: Economia, Mercati & Politica\n"
                                        "OSPITI: NESSUNO\n"
                                        "ARGOMENTO: Bilancio pubblico e mercati obbligazionari\n"
                                        "SINTESI_TEMA: Analisi sui tassi e sostenibilità fiscale.\n"
                                        "PARAGRAFO: Articolo generato con successo dopo il fallback automatico senza VideoMetadata."
                                    ),
                                    thought=False,
                                )
                            ]
                        )
                    )
                ]
            )

        summarizer.client = SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate_content)
        )
        summarizer._build_video_part = fake_build

        res = summarizer._generate_multimodal_with_retry(
            "https://www.youtube.com/watch?v=test123",
            "Prompt",
        )
        self.assertIsNotNone(res)
        self.assertEqual(build_flags, [True, False])

    def test_summarize_audio_content_caps_to_degraded_brief_when_no_transcript_and_mm_fails(self):
        summarizer = ContentSummarizer(api_key="fake-key")
        summarizer.client = MagicMock()

        captured_prompts = []

        def fake_generate_text(prompt, video_url=None):
            captured_prompts.append(prompt)
            # Even if model tries to emit COMPLETO, summarizer must cap tier to brief and mark is_degraded=True
            return (
                "FORMATO: COMPLETO\n"
                "SEZIONE: Geopolitica, Storia & Difesa\n"
                "OSPITI: NESSUNO\n"
                "ARGOMENTO: Crisi internazionali dai capitoli del video\n"
                "SINTESI_TEMA: Spunto sui capitoli annunciati nella descrizione.\n"
                "PARAGRAFO: L'intervento affronta i temi elencati nei capitoli disponibili: bilancio americano, Hormuz e Israele."
            )

        summarizer._generate_multimodal_with_retry = MagicMock(return_value=None)
        summarizer._generate_with_retry = MagicMock(side_effect=fake_generate_text)

        item = {
            "channel_name": "Example Channel",
            "raw_title": "Stati Uniti, Israele, Hormuz e bilancio USA",
            "published": "2026-11-11T07:00:00Z",
            "url": "https://www.youtube.com/watch?v=KA91uqSPsJI",
            "audio_text": "Titolo: Stati Uniti, Israele\nNote e dettagli:\nCapitolo 1\nCapitolo 2",
        }

        res = summarizer.summarize_audio_content(item)

        self.assertEqual(len(captured_prompts), 1)
        self.assertIn("NON sono disponibili né la trascrizione audio", captured_prompts[0])
        self.assertEqual(res["tier"], "brief")
        self.assertTrue(res["is_degraded"])
        self.assertFalse(res["is_fallback"])

    def test_validate_quality_gate_degraded_handling(self):
        now = datetime.datetime(2026, 11, 11, 8, 30, tzinfo=datetime.timezone.utc)
        yt = DummyYouTubeFetcher(has_errors=False)
        gm = DummyGmailFetcher(has_error=False)

        degraded_item = {
            "source": "Example Channel",
            "topic": "Titolo valido",
            "paragraph": "Testo valido di oltre trenta caratteri basato sulle sole note.",
            "is_fallback": False,
            "is_degraded": True,
        }
        healthy_item = {
            "source": "DealBook",
            "topic": "Notizia mercati",
            "paragraph": "Paragrafo completo e sano ottenuto dalla newsletter senza errori.",
            "is_fallback": False,
            "is_degraded": False,
        }

        # All degraded -> blocked
        ok_all_deg, reasons_all_deg = run_review.validate_quality_gate(
            yt, gm, [], [], [degraded_item], [], now
        )
        self.assertFalse(ok_all_deg)
        self.assertTrue(any("degradata" in r.lower() for r in reasons_all_deg))

        # Mix with at least 1 healthy article -> passes
        ok_mixed, reasons_mixed = run_review.validate_quality_gate(
            yt, gm, [], [], [degraded_item], [healthy_item], now
        )
        self.assertTrue(ok_mixed, msg=f"Unexpected reasons: {reasons_mixed}")

    def test_example_config_is_valid(self):
        cfg_path = PRESS_DIR / "config.example.json"
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)

        newsletters = cfg.get("newsletters", [])
        self.assertTrue(newsletters)
        for n in newsletters:
            self.assertTrue(n.get("id") and n.get("sender"))
        for ch in cfg.get("youtube_channels", []):
            self.assertTrue(ch.get("channel_id"))

    def test_gmail_fetcher_strips_tracking_ctas_and_preserves_past_15k(self):
        fetcher = GmailFetcher(
            email_address="user@example.com",
            app_password="pwd",
            newsletters=[],
            start_time=datetime.datetime.now(datetime.timezone.utc),
            end_time=datetime.datetime.now(datetime.timezone.utc),
        )

        filler_block = ("Analisi editoriale dettagliata sul mercato pubblicitario. " * 260)  # ~15,600 chars
        html = f"""
        <html><body>
          <a href="https://links.morningbrew.com/c/abc?mbadid=99999">Sponsored Click Here</a>
          <a href="https://substack.com/app">View Online</a>
          <a href="https://substack.com/subscribe">Subscribe</a>
          <a href="https://substack.com/upgrade">Upgrade to paid</a>
          <p>{filler_block}</p>
          <p>SECONDO TEMA AEO: Answer Engine Optimization cambia la strategia dei brand.
             Leggi lo <a href="https://example.com/studio-aeo">studio completo</a>.</p>
        </body></html>
        """
        msg = EmailMessage()
        msg.set_content(html, subtype="html")

        cleaned = fetcher._extract_clean_text(msg)
        self.assertNotIn("mbadid=", cleaned)
        self.assertNotIn("https://links.morningbrew.com", cleaned)
        self.assertNotIn("https://substack.com/app", cleaned)
        self.assertNotIn("https://substack.com/subscribe", cleaned)
        self.assertNotIn("https://substack.com/upgrade", cleaned)
        self.assertNotIn("View Online", cleaned)
        self.assertNotIn("Upgrade to paid", cleaned)
        self.assertIn("SECONDO TEMA AEO", cleaned)
        self.assertIn("[studio completo](https://example.com/studio-aeo)", cleaned)
        self.assertGreater(len(cleaned), 15000)


if __name__ == "__main__":
    unittest.main()
