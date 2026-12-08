import os
import re
import time
from typing import List, Dict, Any, Optional

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

from src.utils import format_date_italian

VALID_SECTIONS = [
    "Geopolitica, Storia & Difesa",
    "Economia, Mercati & Politica",
    "Tecnologia, Scienza & IA",
    "Società, Cultura & Lavoro"
]

SYSTEM_PROMPT = """Sei un redattore di un autorevole quotidiano cartaceo. Il tuo compito è scrivere articoli di sintesi densi ma limpidi, scorrevoli e calibrati esattamente sul profilo di conoscenza del lettore.

Regole Fondamentali di Stile, Chiarezza e Selezione:

1. DRITTO ALLA SOSTANZA & ZERO ALLUCINAZIONI:
   - NON introdurre MAI il format del canale o il carattere dell'autore (VIETATO scrivere frasi come "Nel consueto appuntamento...", "Con il suo piglio dissacrante il conduttore...", "L'esperto ci spiega...", "In questo video...").
   - Inizia immediatamente con la notizia, i fatti, i dati o la tesi centrale dell'analisi.
   - REGOLA ANTI-ALLUCINAZIONE: Basati ESCLUSIVAMENTE sui fatti, dati e interventi realmente presenti nella trascrizione, nella descrizione o nel video fornito. Se per un contenuto il materiale testuale contiene solo il titolo senza trascrizione né note sostanziali, NON inventare mai fatti o dichiarazioni: sintetizzalo come `SPUNTO` prudente basandoti solo sugli elementi certi oppure usa `SCARTA` se il solo titolo non offre alcuno spunto informativo.

2. PROSA FLUIDA E NATURALE (STOP "EFFETTO DIZIONARIO" E PAROLONI ACCADEMICI):
   - VIETATO usare paroloni accademici, burocratici o sociologici artificiosi (es. VIETATO scrivere *aporia*, *populismo cognitivo*, *radicalizzazione asimmetrica*, *poly-crisis*, *delibandi animus*, *misattribution of arousal*, *iniquità orizzontale*). Usa un italiano giornalistico limpido, concreto e naturale.
   - Evita l'"effetto dizionario" (non interrompere continuamente la lettura con fredde definizioni scolastiche tra parentesi dopo ogni termine inglese).
   - Dai per scontate SOLO le basi quotidiane (es. *inflazione*, *PIL*, *deficit*, *tassi d'interesse*, *dazi*, *azioni/obbligazioni*, *intelligenza artificiale*, *LLM*, *prompt*, *workflow*, *criptovalute*, *bug*, *sciopero*): non spiegarle mai.
   - Quando incontri un concetto di livello INTERMEDIO o AVANZATO (es. *distillation*, *reward hacking*, *tax expenditure*, *documento S-1*, *safe withdrawal rate*, *pivot* della Fed, *lawfare*, *weaponization of interdependence*), spiegalo in modo semplice e discorsivo DENTRO la frase, chiarendo subito *come funziona in pratica e perché è rilevante*.

3. CALIBRAZIONE DELLA SCRITTURA PER ARGOMENTO (IN BASE ALLA CONOSCENZA DEL LETTORE):
   - **Tecnologia, Scienza & IA** (Il lettore ha una conoscenza media di AI/Digital Business, ma NON è uno sviluppatore):
     * Taglia i nomi di librerie, chiamate di sistema o componenti infrastrutturali per programmatori puri (es. NON elencare *Kata Containers*, *gVisor*, *SOCK_DGRAM*, *PF_INET*, *endianness*, *file descriptor*).
     * Spiega invece in parole semplici e intuitive **cosa succede nel meccanismo, qual è il problema o la vulnerabilità, e qual è l'impatto pratico o di business** (es. invece di scrivere "evadono da Kata Containers e gVisor con attacchi side-channel", spiega semplicemente che gli agenti IA sono riusciti a bucare gli ambienti software isolati in cui erano rinchiusi leggendo i segnali fisici del processore).
     * Per la scienza/medicina/chimica, spiega sempre il meccanismo biologico o fisico in modo divulgativo, semplice e immediato.
   - **Economia, Mercati & Politica** (Conoscenza media):
     * Non usare formule astratte da economisti date per scontate; spiega sempre il **nesso causa-effetto concreto** (chi ci guadagna, chi ci perde e perché funziona così: es. perché alzare la soglia della *flat tax* crea una disparità rispetto ai dipendenti a parità di reddito, o perché ridurre la tassa sugli affitti senza aumentare le case disponibili finisce per far salire i canoni).
   - **Geopolitica, Storia & Difesa** (Conoscenza media):
     * Sciogli SEMPRE le sigle militari, aerospaziali o diplomatiche (es. non scrivere mai solo *FCAS* e *GCAP*, ma specifica che sono i programmi congiunti europei per i caccia di nuova generazione; spiega cosa sono l'orbita bassa *LEO* o i droni *Geran-4*).
     * Quando citi dottrine strategiche (es. *Heartland*, *Rimland*) o armamenti, chiarisci subito in modo semplice perché spostano gli equilibri sul campo.
   - **Società, Cultura & Lavoro**:
     * Racconta la tesi centrale e i riferimenti storici, filosofici o letterari in modo fluido, piano e coinvolgente, senza mai usare gergo accademico.

4. MENZIONE DEGLI OSPITI E ATTRIBUZIONE DELLE TESI:
   - Se nel video o nella live sono presenti OSPITI, intervistati o più relatori in dibattito/tavola rotonda, indicali nel campo `OSPITI:` con Nome Cognome e ruolo/qualifica sintetica tra parentesi. Se è un monologo del solo titolare del canale, scrivi `OSPITI: NESSUNO`.
   - Nel corpo del `PARAGRAFO`, attribuisci esplicitamente chi sostiene quale posizione o analisi (es. «Secondo l'economista Mario Rossi..., mentre l'analista militare Anna Bianchi rileva che...»).

5. FILTRO DI PROFONDITÀ A 3 LIVELLI (`FORMATO: COMPLETO | SPUNTO | SCARTA`):
   - `COMPLETO` (180-250 parole; fino a 280-320 per live multi-tema o dibattiti a più voci): per i temi core (Geopolitica, Storia e Difesa; Macroeconomia, Mercati, Finanza, Fisco e Politica; Strategie di Business, Piattaforme Digitali, Impatto e Sicurezza dell'IA, Scienza; Società, Cultura, Filosofia e Lavoro).
   - `SPUNTO` (35-60 parole, 2-3 righe asciutte): da usare OBBLIGATORIAMENTE per queste 6 categorie secondarie, estraendo SOLO il concetto o lo spunto di riflessione in linguaggio semplice:
     1) Tutorial di programmazione pura, sintassi, codice o networking a basso livello (ignora il codice, racconta solo la filosofia progettuale di fondo).
     2) Demo funzionali o changelog di tool/app personali (ignora le singole funzioni, racconta solo l'idea di prodotto, il problema risolto o la scelta di licenza/business).
     3) Workflow pratici e operativi con AI o coding agent (condensa il principio metodologico e il beneficio pratico).
     4) Puntate lifestyle, psicologia o benessere personale (condensa la tesi centrale).
     5) Casi di cronaca minore, curiosità o true crime (riassumi il fatto e il principio giuridico/sociale).
     6) Q&A personali, chiacchiere con la chat o vlog dei creator (estrai lo spunto di riflessione più interessante).
   - `SCARTA`: usa `SCARTA` SOLO se il contenuto è letteralmente privo di qualsiasi notizia o spunto di riflessione (es. sessione di codice muto, test tecnico, pura autopromozione).

6. NESSUNO SPONSOR E FORMATO UNICO:
   - Ignora completamente sponsorizzazioni, inviti a iscriversi o autopromozioni.
   - Ogni pezzo deve essere un PARAGRAFO UNICO discorsivo (nessun elenco puntato). Conserva eventuali link esterni nel formato `[testo](url)`.
"""


class ContentSummarizer:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.client = None
        # Priorità ai modelli flash-lite (500 richieste/giorno nel Free Tier) con fallback su flash standard.
        # Usa solo nomi GA (compatibili con API v1 usata di default da google-genai >= 3.1.0 e v1beta).
        self.candidate_models = [
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.8-flash"
        ]
        self.exhausted_models = set()
        # Modelli che non supportano thinking_budget=0 (es. gemini-3.5-flash-lite restituisce 400 INVALID_ARGUMENT)
        self.no_thinking_models = {"gemini-3.5-flash-lite"}
        if self.api_key and genai:
            try:
                if types is not None and hasattr(types, "HttpOptions"):
                    self.client = genai.Client(
                        api_key=self.api_key,
                        http_options=types.HttpOptions(timeout=150000)
                    )
                else:
                    self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                print(f"[Summarizer] Inizializzazione Gemini fallita: {e}")

    @staticmethod
    def _is_daily_quota_error(err_str: str) -> bool:
        low = (err_str or "").lower()
        return any(tok in low for tok in ("per day", "daily", "perday", "per_day"))

    @staticmethod
    def _is_transient_error(err_str: str) -> bool:
        low = (err_str or "").lower()
        return any(code in low for code in (
            "429", "resource_exhausted", "503", "unavailable",
            "504", "deadline_exceeded", "timed out", "timeout", "connection"
        ))

    def _build_video_part(self, video_url: str, use_video_metadata: bool = True) -> Any:
        if (
            use_video_metadata
            and types is not None
            and hasattr(types, "VideoMetadata")
            and hasattr(types, "FileData")
            and hasattr(types, "Part")
        ):
            try:
                return types.Part(
                    file_data=types.FileData(file_uri=video_url, mime_type="video/mp4"),
                    video_metadata=types.VideoMetadata(fps=0.1)
                )
            except Exception:
                pass
        return types.Part.from_uri(file_uri=video_url, mime_type="video/mp4")

    def _generate_multimodal_with_retry(self, video_url: str, prompt: str) -> Optional[str]:
        if not self.client or not video_url or types is None:
            return None

        # Per l'ascolto audio/video integrale da URL YouTube privilegiamo prima i modelli Flash completi
        # (massima fedeltà su parlato lungo e nomi propri), poi i modelli flash-lite come fallback.
        ordered_mm_models = [m for m in self.candidate_models if "lite" not in m] + [
            m for m in self.candidate_models if "lite" in m
        ]
        active_models = [m for m in ordered_mm_models if m not in self.exhausted_models]
        if not active_models:
            active_models = ordered_mm_models

        for model_name in active_models:
            use_video_metadata = True
            for attempt in range(2):
                try:
                    video_part = self._build_video_part(video_url, use_video_metadata=use_video_metadata)
                    contents = [
                        video_part,
                        f"{SYSTEM_PROMPT}\n\n{prompt}"
                    ]
                    response = self.client.models.generate_content(
                        model=model_name,
                        contents=contents
                    )
                    res_text = self._extract_clean_model_text(response)
                    if res_text and len(res_text.strip()) > 60:
                        return res_text
                    print(f"[Summarizer] Multimodale {model_name} risposta vuota/troppo corta al tentativo {attempt + 1}/2.")
                except Exception as e:
                    err_str = str(e)
                    is_metadata_arg_err = (
                        use_video_metadata
                        and ("video_metadata" in err_str.lower() or "invalid_argument" in err_str.lower() or "400" in err_str)
                    )
                    if is_metadata_arg_err:
                        print(f"[Summarizer] Multimodale {model_name} non accetta VideoMetadata, riprovo senza.")
                        use_video_metadata = False
                        continue
                    print(f"[Summarizer] Multimodale {model_name} tentativo {attempt + 1}/2 fallito: {err_str[:180]}")
                    if self._is_daily_quota_error(err_str):
                        self.exhausted_models.add(model_name)
                        break
                    if self._is_transient_error(err_str) and attempt == 0:
                        time.sleep(3.0)
                        continue
                    break
        return None

    def _generate_with_retry(self, prompt: str, video_url: Optional[str] = None) -> Optional[str]:
        if not self.client:
            return None
        time.sleep(0.3)

        # Pausa di cortesia anti rate-limit RPM (Free Tier: 15 req/min -> ~4s di intervallo)
        time.sleep(3.0)

        # Se è presente un URL YouTube (solo quando manca la trascrizione testuale), tenta l'ascolto nativo multimodale
        if video_url and types is not None:
            mm_text = self._generate_multimodal_with_retry(video_url, prompt)
            if mm_text:
                return mm_text

        # Esecuzione su testo (newsletter o video con trascrizione già estratta)
        base_gen_config = None
        if types is not None and hasattr(types, "GenerateContentConfig") and hasattr(types, "ThinkingConfig"):
            try:
                base_gen_config = types.GenerateContentConfig(
                    thinking_config=types.ThinkingConfig(thinking_budget=0)
                )
            except Exception:
                base_gen_config = None

        backoff_delays = [5.0, 15.0, 25.0]
        active_models = [m for m in self.candidate_models if m not in self.exhausted_models]
        if not active_models:
            active_models = self.candidate_models

        for model_name in active_models:
            use_gen_config = None if model_name in self.no_thinking_models else base_gen_config
            err_str = ""
            for attempt, delay in enumerate(backoff_delays):
                try:
                    kwargs = {
                        "model": model_name,
                        "contents": [{"text": SYSTEM_PROMPT}, {"text": prompt}]
                    }
                    if use_gen_config is not None:
                        kwargs["config"] = use_gen_config
                    response = self.client.models.generate_content(**kwargs)
                    res_text = self._extract_clean_model_text(response)
                    if res_text:
                        return res_text
                    print(f"[Summarizer] {model_name} risposta vuota al tentativo {attempt + 1}.")
                except Exception as e:
                    err_str = str(e)
                    is_arg_error = (
                        "thinking" in err_str.lower()
                        or "invalid_argument" in err_str.lower()
                        or "400" in err_str
                    )
                    if is_arg_error and use_gen_config is not None:
                        print(f"[Summarizer] {model_name} non accetta thinking_config ({err_str[:100]}), riprovo senza.")
                        self.no_thinking_models.add(model_name)
                        use_gen_config = None
                        continue

                    print(f"[Summarizer] {model_name} tentativo {attempt + 1}/{len(backoff_delays)} fallito: {err_str[:180]}")
                    if self._is_daily_quota_error(err_str):
                        self.exhausted_models.add(model_name)
                        break
                    if self._is_transient_error(err_str):
                        if attempt < len(backoff_delays) - 1:
                            time.sleep(delay)
                            continue
                        break
                    break
        print("[Summarizer ERROR] Impossibile ottenere risposta da nessun modello Gemini candidato.")
        return None

    def summarize_newsletter(self, item: Dict[str, Any]) -> Dict[str, Any]:
        source = item.get("name", "Newsletter")
        subject = item.get("subject", "")
        content = item.get("content", "")
        raw_date = item.get("date", "")
        formatted_date = format_date_italian(raw_date, include_time=False)

        if self.client:
            prompt = f"""Scrivi un articolo di rassegna stampa basato su questa newsletter:
FONTE: {source}
OGGETTO: {subject}
TESTO:
{content[:25000]}

Istruzioni di scrittura e chiarezza:
- Vai subito al nocciolo delle notizie e dei dati senza preamboli sulla newsletter.
- Se la newsletter contiene più notizie, temi o sezioni editoriali distinte (es. briefing quotidiani o multi-tema), copri in modo equilibrato tutti i principali argomenti editoriali dall'inizio alla fine del testo senza fermarti al solo primo blocco, ignorando invece eventuali inserti pubblicitari o "Sponsored By".
- Stabilisci il FORMATO: usa `COMPLETO` (180-250 parole) per le normali edizioni informative; usa `SPUNTO` (35-60 parole, 2-3 righe) solo se la newsletter è un tutorial puramente tecnico/operativo o una curiosità minore; usa `SCARTA` solo se è un messaggio promozionale/di servizio (es. email di benvenuto) privo di notizie o analisi.
- CALIBRAZIONE SULLA CONOSCENZA DEL LETTORE:
  * Usa una prosa fluida, limpida e naturale: evita paroloni accademici e non fare "effetto dizionario" con definizioni scolastiche tra parentesi.
  * Dai per scontate solo le basi quotidiane (inflazione, PIL, LLM, deficit, dazi, azioni/obbligazioni).
  * Spiega in modo semplice e discorsivo DENTRO la frase i concetti di livello intermedio/avanzato (es. *distillation*, *reward hacking*, *documento S-1*, *tax expenditure*), chiarendo come funzionano in concreto e perché contano.
  * Se il tema è Tech/IA/Cybersecurity, taglia i nomi di librerie o componenti per soli programmatori (es. *gVisor*, *Kata Containers*) e spiega in parole semplici il meccanismo e l'impatto pratico.
  * Se il tema è Economia/Finanza, spiega sempre il nesso causa-effetto concreto. Se è Geopolitica/Difesa, sciogli sempre sigle e dottrine.
- Conserva eventuali link significativi alle fonti esterne nel formato `[testo](url)`.
- Scegli la SEZIONE più adatta tra: {", ".join(VALID_SECTIONS)}.

Formatta la risposta ESATTAMENTE così (una sola volta, senza ripetere le etichette nel testo):
FORMATO: <COMPLETO oppure SPUNTO oppure SCARTA>
SEZIONE: <Una delle 4 sezioni indicate>
OSPITI: NESSUNO
ARGOMENTO: <Titolo giornalistico asciutto e incisivo, max 10 parole>
SINTESI_TEMA: <Una singola riga di riassunto sul tema trattato, max 15-18 parole>
PARAGRAFO: <Il paragrafo unico dell'articolo o dello spunto>
"""
            raw_text = self._generate_with_retry(prompt)
            if raw_text:
                res = self._parse_discursive_response(raw_text, source, default_topic=subject)
                if res["tier"] != "skip" and len(res.get("paragraph", "")) < 40:
                    retry_text = self._generate_with_retry(prompt)
                    if retry_text:
                        retry_res = self._parse_discursive_response(retry_text, source, default_topic=subject)
                        if len(retry_res.get("paragraph", "")) >= 40 or retry_res["tier"] == "skip":
                            res = retry_res
                if res["tier"] == "skip" or len(res.get("paragraph", "")) >= 40:
                    res["date"] = formatted_date
                    res["url"] = ""
                    return res

        fallback = self._fallback_discursive_summary(source, subject, content)
        fallback["date"] = formatted_date
        fallback["url"] = ""
        return fallback

    def summarize_audio_content(self, item: Dict[str, Any]) -> Dict[str, Any]:
        creator = item.get("channel_name", "Autore")
        audio_text = item.get("audio_text", "")
        raw_title = item.get("raw_title", "")
        raw_date = item.get("published", "")
        formatted_date = format_date_italian(raw_date, include_time=False)
        video_url = item.get("url", "")

        has_full_transcript = "Trascrizione audio:" in audio_text and len(audio_text) > 500
        used_multimodal = False

        if self.client:
            material_header = (
                "MATERIALE (Descrizione/Note + Trascrizione dell'intero intervento):"
                if has_full_transcript
                else (
                    "NOTA OPERATIVA MULTIMODALE: NON hai la trascrizione testuale completa. "
                    "Ti è stato allegato direttamente il video YouTube: ASCOLTA ATTENTAMENTE l'audio completo "
                    "dall'inizio alla fine prima di scrivere qualsiasi frase, verificando nomi propri, cifre e "
                    "posizioni reali pronunciate nel parlato (usa le note sotto solo come indice dei capitoli).\n"
                    "INDICE E DESCRIZIONE PARZIALE:"
                )
            )
            prompt = f"""Analizza questo intervento pubblicato sul canale {creator} e redigi il pezzo per la rassegna stampa:
CANALE: {creator}
TITOLO ORIGINALE: {raw_title}
{material_header}
{audio_text[:300000]}

Istruzioni obbligatorie:
1. CLASSIFICAZIONE DEL CONTENUTO (`FORMATO`):
   - `COMPLETO` (180-250 parole; fino a 280-320 per live multi-tema o dibattiti complessi): per analisi di geopolitica, storia, difesa, macroeconomia, finanza, fisco, politica, strategie di business/piattaforme, impatto/sicurezza dell'IA, scienza, cultura, filosofia e società. Copri tutti i temi principali affrontati dall'inizio alla fine dell'intervento.
   - `SPUNTO` (35-60 parole, 2-3 righe asciutte): per tutorial di programmazione/networking/codice, demo di app personali, workflow pratici con AI/coding agent, puntate lifestyle/psicologia/benessere, casi di cronaca minore/curiosità/true crime, o Q&A/chiacchiere personali. Per gli `SPUNTO`, IGNORA i dettagli tecnici o di codice e condensa ESCLUSIVAMENTE l'idea concettuale, metodologica o lo spunto di riflessione in parole semplici.
   - `SCARTA`: solo se il video non contiene alcuno spunto di riflessione (es. solo codice muto o pura promozione) o se non sono disponibili né trascrizione né descrizione e il titolo è troppo generico.
2. OSPITI E INTERLOCUTORI (`OSPITI` + attribuzione nel testo):
   - Verifica dal titolo, dalla descrizione e dall'intera trascrizione se partecipano OSPITI, intervistati o più relatori in dibattito/tavola rotonda.
   - Se ci sono ospiti o più voci, indicali in `OSPITI:` con Nome Cognome e ruolo/qualifica sintetica tra parentesi (es. `Anna Bianchi (analista militare), Mario Rossi (economista)`). Se parla solo il titolare del canale in monologo, scrivi `OSPITI: NESSUNO`.
   - Quando ci sono ospiti o più relatori, nel `PARAGRAFO` attribuisci chiaramente chi ha detto cosa e quale tesi sostiene ciascun partecipante.
3. CALIBRAZIONE SULLA CONOSCENZA DEL LETTORE E CHIAREZZA ESPLICATIVA:
   - Entra IMMEDIATAMENTE nel merito delle notizie, dei dati e delle tesi (zero frasi sul format del canale o sullo stile del conduttore) e ignora gli sponsor.
   - Scrivi in una prosa giornalistica fluida, limpida e naturale: bandisci paroloni accademici/sociologici inutili (es. *aporia*, *populismo cognitivo*, *poly-crisis*) ed evita fredde definizioni da vocabolario tra parentesi.
   - Dai per scontate solo le basi quotidiane (inflazione, PIL, deficit, tassi, dazi, LLM, bug), ma spiega in modo semplice e discorsivo DENTRO la frase i concetti di livello intermedio o avanzato:
     * **Tech/IA/Scienza**: taglia i nomi di librerie, chiamate di sistema o protocolli per soli programmatori (es. *gVisor*, *SOCK_DGRAM*, *endianness*) e spiega in parole semplici il meccanismo e l'impatto pratico.
     * **Economia/Fisco/Mercati**: spiega sempre il meccanismo causa-effetto concreto (chi ci guadagna, chi ci perde e perché), evitando formule astratte.
     * **Geopolitica/Difesa**: sciogli sempre sigle (es. *FCAS*, *GCAP*, *LEO*) e dottrine strategiche (*Heartland*, *Rimland*) spiegando subito perché contano sul campo.
     * **Cultura/Società**: racconta la tesi in modo fluido e diretto senza gergo accademico.
   - Scegli la SEZIONE più adatta tra: {", ".join(VALID_SECTIONS)}.

Formatta la risposta ESATTAMENTE così (senza MAI ripetere le etichette dentro il paragrafo):
FORMATO: <COMPLETO oppure SPUNTO oppure SCARTA>
SEZIONE: <Una delle 4 sezioni indicate>
OSPITI: <Nome Cognome (qualifica), ... oppure NESSUNO>
ARGOMENTO: <Titolo giornalistico asciutto e incisivo sui fatti trattati, max 10 parole>
SINTESI_TEMA: <Una singola riga di riassunto sul tema trattato, max 15-18 parole>
PARAGRAFO: <Il paragrafo unico dell'articolo (180-250 parole se COMPLETO, 35-60 parole se SPUNTO)>
"""
            degraded_prompt = f"""Analizza le SOLE informazioni testuali certe disponibili per questo intervento su {creator} e redigi uno spunto prudente.
ATTENZIONE: Per questo video NON sono disponibili né la trascrizione audio né l'analisi multimodale diretta.

CANALE: {creator}
TITOLO ORIGINALE: {raw_title}
NOTE E CAPITOLI DISPONIBILI:
{audio_text[:8000]}

Istruzioni inderogabili anti-allucinazione:
- Usa ESCLUSIVAMENTE `FORMATO: SPUNTO` (35-55 parole) basandoti SOLO sui fatti certi presenti nel titolo e nelle note/capitoli qui sopra, oppure `FORMATO: SCARTA` se titolo e note non contengono alcun tema informativo concreto.
- VIETATO scrivere un `COMPLETO` o inventare tesi, dichiarazioni, cifre o analisi di ospiti non presenti esplicitamente nel materiale testuale sopra.
- Indica in `OSPITI:` eventuali interlocutori citati esplicitamente nel titolo/note (altrimenti `NESSUNO`).
- Scegli la SEZIONE più adatta tra: {", ".join(VALID_SECTIONS)}.

Formatta la risposta ESATTAMENTE così (una sola volta, senza ripetere le etichette nel paragrafo):
FORMATO: <SPUNTO oppure SCARTA>
SEZIONE: <Una delle 4 sezioni indicate>
OSPITI: <Nome Cognome (qualifica), ... oppure NESSUNO>
ARGOMENTO: <Titolo giornalistico asciutto basato su titolo e capitoli, max 10 parole>
SINTESI_TEMA: <Una singola riga sui temi annunciati, max 15-18 parole>
PARAGRAFO: <Spunto asciutto di 35-55 parole basato solo sugli elementi certi sopra>
"""
            raw_text = None
            active_prompt = prompt
            if has_full_transcript:
                raw_text = self._generate_with_retry(prompt)
            else:
                if video_url:
                    raw_text = self._generate_multimodal_with_retry(video_url, prompt)
                    used_multimodal = bool(raw_text)
                if not raw_text:
                    print(f"[Summarizer] Avvio sintesi prudente su sole note per '{creator}' (trascrizione e multimodale assenti).")
                    active_prompt = degraded_prompt
                    raw_text = self._generate_with_retry(degraded_prompt)

            if raw_text:
                res = self._parse_discursive_response(raw_text, creator, default_topic=raw_title)
                if res["tier"] != "skip" and len(res.get("paragraph", "")) < 40:
                    retry_text = self._generate_with_retry(active_prompt)
                    if retry_text:
                        retry_res = self._parse_discursive_response(retry_text, creator, default_topic=raw_title)
                        if len(retry_res.get("paragraph", "")) >= 40 or retry_res["tier"] == "skip":
                            res = retry_res

                if res["tier"] == "skip" or len(res.get("paragraph", "")) >= 40:
                    is_degraded_audio = (not has_full_transcript) and (not used_multimodal) and (len(audio_text) < 1500)
                    if is_degraded_audio:
                        if res["tier"] == "full":
                            res["tier"] = "brief"
                        res["is_degraded"] = True
                    else:
                        res["is_degraded"] = False
                    res["date"] = formatted_date
                    res["url"] = video_url
                    return res

        fallback = self._fallback_discursive_summary(creator, raw_title, audio_text)
        fallback["date"] = formatted_date
        fallback["url"] = video_url
        return fallback

    def _extract_clean_model_text(self, response: Any) -> str:
        try:
            parts = response.candidates[0].content.parts
            texts = [p.text for p in parts if hasattr(p, "text") and p.text and not getattr(p, "thought", False)]
            if texts:
                return "".join(texts).strip()
            if hasattr(response, "text") and response.text:
                return response.text.strip()
        except Exception:
            return (getattr(response, "text", "") or "").strip()
        return ""

    def _normalize_section(self, raw_sec: str, source: str, topic: str) -> str:
        raw_lower = (raw_sec or "").lower()
        for valid in VALID_SECTIONS:
            if valid.lower() in raw_lower or any(w in raw_lower for w in valid.lower().split(",")[0].split()):
                return valid
        # Fallback euristico per fonte/tema
        combined = f"{source} {topic}".lower()
        if any(k in combined for k in ["storia", "guerra", "israele", "ucraina", "trump", "geopolitica", "world", "difesa", "nato"]):
            return "Geopolitica, Storia & Difesa"
        if any(k in combined for k in ["ai", "openai", "tech", "algoritm", "software", "codice", "scienza"]):
            return "Tecnologia, Scienza & IA"
        if any(k in combined for k in ["finanz", "bilancio", "econom", "tasse", "mercati", "politica"]):
            return "Economia, Mercati & Politica"
        return "Società, Cultura & Lavoro"

    @staticmethod
    def _normalize_tier(raw_format: str) -> str:
        val = (raw_format or "").strip().upper()
        if any(k in val for k in ["SCARTA", "SKIP", "IGNORA"]):
            return "skip"
        if any(k in val for k in ["SPUNTO", "BREVE", "IN BREVE", "BRIEF", "ACCENNO"]):
            return "brief"
        return "full"

    @staticmethod
    def _clean_guests(raw_guests: str, source: str) -> str:
        val = (raw_guests or "").strip().strip("*").strip('"').strip()
        if not val:
            return ""
        val_upper = val.upper()
        if val_upper in {"NESSUNO", "NESSUNA", "NO", "N/A", "NONE", "-", "ASSENTI", "MONOLOGO"}:
            return ""
        if val_upper.startswith("NESSUN"):
            return ""
        # Se il modello ha scritto solo il nome del canale/autore solitario, ignora
        source_clean = re.sub(r"\(.*?\)", "", source or "").strip().lower()
        if source_clean and val.lower() == source_clean:
            return ""
        return val

    def _parse_discursive_response(self, text: str, source: str, default_topic: str) -> Dict[str, Any]:
        raw_format = "COMPLETO"
        section = ""
        guests = ""
        topic = default_topic
        brief = ""
        paragraph_lines: List[str] = []
        in_paragraph = False

        header_prefixes = ("FORMATO:", "SEZIONE:", "OSPITI:", "ARGOMENTO:", "SINTESI_TEMA:", "PARAGRAFO:")

        for line in text.splitlines():
            line_str = line.strip()
            if not line_str:
                continue
            clean_check = re.sub(r"^[*#\-\s]+", "", line_str)
            upper_check = clean_check.upper()

            if upper_check.startswith("FORMATO:"):
                raw_format = clean_check.split(":", 1)[1].strip().strip("*").strip()
                in_paragraph = False
            elif upper_check.startswith("SEZIONE:"):
                section = clean_check.split(":", 1)[1].strip().strip("*").strip()
                in_paragraph = False
            elif upper_check.startswith("OSPITI:"):
                guests = clean_check.split(":", 1)[1].strip().strip("*").strip()
                in_paragraph = False
            elif upper_check.startswith("ARGOMENTO:"):
                parsed_topic = clean_check.split(":", 1)[1].strip().strip("*").strip('"').strip()
                if len(parsed_topic) >= 4:
                    topic = parsed_topic
                in_paragraph = False
            elif upper_check.startswith("SINTESI_TEMA:"):
                brief = clean_check.split(":", 1)[1].strip().strip("*").strip('"')
                in_paragraph = False
            elif upper_check.startswith("PARAGRAFO:"):
                in_paragraph = True
                first_part = clean_check.split(":", 1)[1].strip()
                if first_part:
                    paragraph_lines.append(first_part)
            elif in_paragraph:
                if not any(upper_check.startswith(hp) for hp in header_prefixes):
                    paragraph_lines.append(line_str)

        paragraph = " ".join(paragraph_lines).strip()
        if not paragraph:
            # Fallback: rimuovi tutte le righe che iniziano con le etichette note
            filtered = []
            for line in text.splitlines():
                s = re.sub(r"^[*#\-\s]+", "", line.strip())
                if not any(s.upper().startswith(hp) for hp in header_prefixes) and s:
                    filtered.append(line.strip())
            paragraph = " ".join(filtered).strip()

        # Pulizia difensiva da eventuali etichette inline residue
        paragraph = re.sub(
            r"\b(?:FORMATO|SEZIONE|OSPITI|ARGOMENTO|SINTESI_TEMA|PARAGRAFO)\s*:\s*",
            "",
            paragraph,
            flags=re.IGNORECASE
        ).strip()
        paragraph = re.sub(r"^\s*[-*•\d\.]+\s*", "", paragraph, flags=re.MULTILINE)
        paragraph = " ".join([p.strip() for p in paragraph.splitlines() if p.strip()])

        normalized_section = self._normalize_section(section, source, topic)
        tier = self._normalize_tier(raw_format)
        cleaned_guests = self._clean_guests(guests, source)

        return {
            "source": source,
            "section": normalized_section,
            "tier": tier,
            "guests": cleaned_guests,
            "topic": topic,
            "brief": brief or topic,
            "paragraph": paragraph,
            "is_fallback": False,
            "is_degraded": False
        }

    def _fallback_discursive_summary(self, source: str, topic: str, content: str) -> Dict[str, Any]:
        clean_topic = topic.replace("DealBook:", "").replace("The World:", "").strip()
        lines = [l.strip() for l in content.splitlines() if len(l.strip()) > 25 and not l.startswith("Titolo:")]
        body = " ".join(lines[:4]) or f"Approfondimento pubblicato su {source}: {clean_topic}."
        final_topic = clean_topic or f"Analisi da {source}"
        return {
            "source": source,
            "section": self._normalize_section("", source, clean_topic),
            "tier": "brief",
            "guests": "",
            "topic": final_topic,
            "brief": final_topic,
            "paragraph": body[:600],
            "is_fallback": True,
            "is_degraded": True
        }

    def generate_closing_editorial(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Genera l'editoriale finale di poche righe con il succo dell'edizione
        e i Key Takeaways / spunti di riflessione della giornata.
        """
        active_items = [it for it in (items or []) if it.get("tier") != "skip"]
        if not active_items:
            return {
                "editorial": "",
                "takeaways": []
            }

        if self.client:
            articles_digest = "\n\n".join([
                f"[{it.get('section')} | {'IN BREVE' if it.get('tier') == 'brief' else 'ARTICOLO'}] "
                f"{it.get('source')} — {it.get('topic')}"
                f"{(' (Ospiti: ' + it['guests'] + ')') if it.get('guests') else ''}\n"
                f"{it.get('paragraph', '')[:800]}"
                for it in active_items
            ])
            prompt = f"""Scrivi l'editoriale finale di chiusura della rassegna stampa di oggi, accompagnato dai Key Takeaways di giornata.

CONTENUTI DELL'EDIZIONE DI OGGI:
{articles_digest}

Istruzioni:
1. EDITORIALE (poche righe, circa 65-95 parole in un unico paragrafo limpido e scorrevole):
   - Tira le fila dell'edizione individuando il filo conduttore concreto che unisce le analisi principali di oggi.
   - Usa un linguaggio chiaro, diretto e concreto (zero paroloni astratti o accademici).
   - Nessun saluto, nessuna frase retorica, nessun meta-commento ("In questa rassegna...", "Gli autori di oggi...").
2. KEY TAKEAWAYS (3 o 4 punti chiave):
   - Ogni punto deve condensare in 1-2 righe chiare il succo essenziale e lo spunto di riflessione concreto sui temi centrali della giornata.
   - Inizia ogni punto con il concetto/tema in grassetto seguito da un trattino lungo (`—`): `**Concetto chiave** — Il succo e lo spunto di riflessione.`

Formatta la risposta ESATTAMENTE così:
EDITORIALE: <Il paragrafo di poche righe dell'editoriale finale>
TAKEAWAY: **<Tema 1>** — <Succo e spunto di riflessione>
TAKEAWAY: **<Tema 2>** — <Succo e spunto di riflessione>
TAKEAWAY: **<Tema 3>** — <Succo e spunto di riflessione>
TAKEAWAY: **<Tema 4>** — <Succo e spunto di riflessione>
"""
            res_text = self._generate_with_retry(prompt)
            if res_text:
                editorial_lines = []
                takeaways = []
                in_editorial = False
                for line in res_text.splitlines():
                    s = line.strip()
                    if not s:
                        continue
                    if s.upper().startswith("EDITORIALE:"):
                        in_editorial = True
                        val = s.split(":", 1)[1].strip()
                        if val:
                            editorial_lines.append(val)
                    elif s.upper().startswith("TAKEAWAY:"):
                        in_editorial = False
                        val = s.split(":", 1)[1].strip().lstrip("-•* ").strip()
                        if val and not val.startswith("**"):
                            val = "**" + val
                        if val:
                            takeaways.append(val)
                    elif s.startswith(("- **", "• **", "* **")):
                        in_editorial = False
                        takeaways.append(s.lstrip("-•* ").strip())
                    elif in_editorial:
                        editorial_lines.append(s)

                editorial_str = " ".join(editorial_lines).strip()
                if editorial_str or takeaways:
                    return {
                        "editorial": editorial_str,
                        "takeaways": takeaways
                    }

        # Fallback sintetico se API non disponibile
        fallback_takeaways = [
            f"**{it.get('source')}** — {it.get('brief') or it.get('topic')}"
            for it in active_items[:4]
        ]
        return {
            "editorial": (
                "Il filo conduttore dell'edizione odierna mette in luce la tensione strutturale tra l'accelerazione tecnologica "
                "e la tenuta dei meccanismi di controllo istituzionale, finanziario e geopolitico: dai rischi operativi dei nuovi "
                "modelli di frontiera alla sostenibilità del debito sovrano e industriale, emerge la necessità di coniugare "
                "innovazione e resilienza sistemica."
            ),
            "takeaways": fallback_takeaways
        }

    def generate_executive_overview(self, items: List[Dict[str, Any]]) -> str:
        res = self.generate_closing_editorial(items)
        return res.get("editorial", "")
