import os
import re
import json
import datetime
import threading
import urllib.request
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor

try:
    from youtube_transcript_api import YouTubeTranscriptApi
except ImportError:
    YouTubeTranscriptApi = None

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

MAX_TRANSCRIPT_CHARS = 300000


class _SilentYtdlpLogger:
    """Sopprime i messaggi rumorosi di yt-dlp (es. bot-check su IP cloud) mantenendo l'ultima riga di errore."""
    def __init__(self):
        self.last_error: str = ""

    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        self.last_error = str(msg).strip()


class YouTubeFetcher:
    def __init__(
        self,
        channels: List[Dict[str, Any]],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        filters: Optional[Dict[str, Any]] = None,
        api_key: Optional[str] = None
    ):
        self.channels = channels
        self.start_time = start_time
        self.end_time = end_time
        self.filters = filters or {}
        self.api_key = (api_key or os.getenv("YOUTUBE_API_KEY", "")).strip()
        cfg_keywords = [k.lower() for k in self.filters.get("skip_keywords", []) if isinstance(k, str)]
        self.coding_markers = list(dict.fromkeys(cfg_keywords))
        self.atom_ns = {
            "atom": "http://www.w3.org/2005/Atom",
            "yt": "http://www.youtube.com/xml/schemas/2015",
            "media": "http://search.yahoo.com/mrss/"
        }
        self.transcript_api = YouTubeTranscriptApi() if YouTubeTranscriptApi else None
        self.channel_errors: Dict[str, str] = {}
        self._fallback_errors: Dict[str, str] = {}
        self._lock = threading.Lock()

    def get_fetch_health(self) -> Dict[str, Any]:
        total = len(self.channels)
        err_count = len(self.channel_errors)
        return {
            "total_channels": total,
            "error_channels": dict(self.channel_errors),
            "has_errors": err_count > 0,
            "is_fatal": err_count >= max(2, total // 3) if total > 0 else False
        }

    def _should_skip_tutorial(self, channel: Dict[str, Any], raw_title: str, description: str) -> bool:
        """
        Scarta preventivamente via keyword solo se esplicitamente forzato sul canale
        e con keyword configurate. Di default i contenuti tecnici non vengono mai
        scartati al buio, ma passati al Summarizer per estrarne uno 'Spunto / In Breve'.
        """
        if not channel.get("skip_tutorials") or not self.coding_markers:
            return False
        combined_check = f"{raw_title} {(description or '')[:300]}".lower()
        return any(marker in combined_check for marker in self.coding_markers)

    def _resolve_channel_id(self, channel: Dict[str, str]) -> Optional[str]:
        """Restituisce il channel_id configurato o tenta di risolverlo dalla pagina del canale."""
        cid = channel.get("channel_id")
        if cid:
            return cid
        url = channel.get("url") or (f"https://www.youtube.com/{channel['handle']}" if channel.get("handle") else "")
        if not url:
            return None
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            m = re.search(r'"externalId":"(UC[a-zA-Z0-9_-]{22})"', html) or re.search(r'channel_id=(UC[a-zA-Z0-9_-]{22})', html)
            if m:
                return m.group(1)
        except Exception:
            pass
        return None

    def _get_video_watch_metadata(self, video_id: str) -> Optional[Dict[str, Any]]:
        """Recupera data, durata in secondi, titolo e descrizione dalla pagina watch del video."""
        url = f"https://www.youtube.com/watch?v={video_id}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
        except Exception:
            return None

        # Data di pubblicazione o avvio streaming
        date_str = None
        m_start = re.search(r'"startTimestamp":"(.*?)"', html)
        if m_start:
            date_str = m_start.group(1)
        else:
            m_pub = re.search(r'"publishDate":"(.*?)"', html)
            if m_pub:
                date_str = m_pub.group(1)
            else:
                m_up = re.search(r'"uploadDate":"(.*?)"', html)
                if m_up:
                    date_str = m_up.group(1)

        # Durata in secondi (per filtrare Shorts e clip brevi < 180s)
        length_seconds = 0
        m_len = re.search(r'"lengthSeconds":"(\d+)"', html)
        if m_len:
            try:
                length_seconds = int(m_len.group(1))
            except ValueError:
                length_seconds = 0

        # Titolo
        title = ""
        m_title = re.search(r'<title>(.*?)</title>', html)
        if m_title:
            title = m_title.group(1).replace(" - YouTube", "").strip()

        # Descrizione
        desc = ""
        m_desc = re.search(r'"shortDescription":"(.*?)"', html)
        if m_desc:
            desc = m_desc.group(1).encode("utf-8").decode("unicode_escape", errors="ignore")

        return {
            "video_id": video_id,
            "title": title,
            "date": date_str,
            "length_seconds": length_seconds,
            "description": desc,
            "url": url
        }

    @staticmethod
    def _parse_iso8601_duration(duration_str: str) -> int:
        if not duration_str:
            return 0
        m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration_str)
        if not m:
            return 0
        h = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = int(m.group(3) or 0)
        return h * 3600 + mins * 60 + secs

    def fetch_channel_via_api(self, channel: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Recupera i video recenti utilizzando la YouTube Data API v3 ufficiale.
        Risolve in modo definitivo i blocchi IP / HTTP 404 dei runner Cloud e non richiede web scraping.
        """
        if not self.api_key:
            return []

        channel_id = self._resolve_channel_id(channel)
        channel_name = channel.get("name", "Canale")
        if not channel_id:
            return []

        inc_videos = channel.get("include_videos", True)
        inc_streams = channel.get("include_streams", False)

        # La playlist degli upload del canale si ottiene sostituendo la 'C' in posizione 1 con 'U'
        uploads_playlist = "UU" + channel_id[2:] if channel_id.startswith("UC") else channel_id

        # 1. Recupera gli ultimi upload della playlist
        pl_url = (
            f"https://www.googleapis.com/youtube/v3/playlistItems"
            f"?part=snippet,contentDetails&playlistId={uploads_playlist}&maxResults=8&key={self.api_key}"
        )
        req = urllib.request.Request(pl_url, headers={"User-Agent": "PressReview/1.0"})

        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                pl_data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"[{channel_name}] YouTube Data API playlistItems fallita ({e}), fallback sui metodi alternativi...")
            raise e

        items = pl_data.get("items", [])
        candidates = []
        for item in items:
            sn = item.get("snippet", {})
            cd = item.get("contentDetails", {})
            vid = cd.get("videoId")
            if not vid:
                continue

            pub_str = sn.get("publishedAt", "")
            try:
                pub_dt = datetime.datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=datetime.timezone.utc)
            except Exception:
                continue

            if not (self.start_time <= pub_dt <= self.end_time):
                continue

            candidates.append({
                "video_id": vid,
                "title": sn.get("title", ""),
                "description": sn.get("description", ""),
                "published_str": pub_str,
                "published_dt": pub_dt
            })

        if not candidates:
            return []

        # 2. Arricchimento con videos.list per durata esatta, stato live e streaming details
        vids_str = ",".join(c["video_id"] for c in candidates)
        v_url = (
            f"https://www.googleapis.com/youtube/v3/videos"
            f"?part=snippet,contentDetails,liveStreamingDetails&id={vids_str}&key={self.api_key}"
        )
        v_req = urllib.request.Request(v_url, headers={"User-Agent": "PressReview/1.0"})

        try:
            with urllib.request.urlopen(v_req, timeout=10) as resp:
                v_data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"[{channel_name}] YouTube Data API videos.list fallita ({e})...")
            raise e

        meta_by_id = {v["id"]: v for v in v_data.get("items", [])}
        recent_entries = []

        for cand in candidates:
            vid = cand["video_id"]
            raw_title = cand["title"]
            description = cand["description"]
            published_str = cand["published_str"]

            meta = meta_by_id.get(vid, {})
            snippet = meta.get("snippet", {})
            content_details = meta.get("contentDetails", {})
            live_details = meta.get("liveStreamingDetails")

            # Escludi dirette non ancora iniziate o programmate
            live_broadcast_content = snippet.get("liveBroadcastContent", "none")
            if live_broadcast_content == "upcoming":
                print(f"[{channel_name}] Scartata live programmata/non iniziata: {raw_title[:45]}")
                continue

            # Durata effettiva (ISO 8601)
            duration_iso = content_details.get("duration", "")
            duration_s = self._parse_iso8601_duration(duration_iso)

            # Salta Shorts / clip brevi (< 180s)
            if 0 < duration_s < 180 or "#shorts" in raw_title.lower():
                print(f"[{channel_name}] Scartato Short/clip breve ({duration_s}s): {raw_title[:45]}")
                continue

            is_live = bool(live_details) or live_broadcast_content in ("live", "completed")

            # Filtro canale: solo live (es. canali che pubblicano solo dirette) vs solo video (escluse live)
            if not inc_videos and inc_streams and not is_live:
                print(f"[{channel_name}] Scartato video registrato (canale configurato solo per live): {raw_title[:45]}")
                continue
            if not inc_streams and is_live:
                print(f"[{channel_name}] Scartata diretta/live (canale configurato solo per video): {raw_title[:45]}")
                continue

            # Usa descrizione più completa se disponibile
            full_desc = snippet.get("description") or description

            # Filtro tutorial opzionale
            if self._should_skip_tutorial(channel, raw_title, full_desc):
                print(f"[{channel_name}] Video scartato da filtro keyword: {raw_title}")
                continue

            audio_text = self._extract_audio_transcript(vid, raw_title, full_desc, is_live=is_live)
            recent_entries.append({
                "channel_name": channel_name,
                "channel_handle": channel.get("handle", ""),
                "video_id": vid,
                "raw_title": raw_title,
                "published": published_str,
                "is_live": is_live,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "audio_text": audio_text
            })

        return recent_entries

    def fetch_channel_videos(self, channel: Dict[str, str]) -> List[Dict[str, Any]]:
        channel_id = self._resolve_channel_id(channel)
        channel_name = channel.get("name", "Canale")
        if not channel_id:
            return []

        feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        req = urllib.request.Request(
            feed_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "application/atom+xml,application/xml,text/xml;q=0.9,*/*;q=0.8"
            }
        )

        root = None
        last_err = None
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    content = response.read()
                    root = ET.fromstring(content)
                    break
            except Exception as e:
                last_err = e
                if attempt == 0:
                    import time
                    time.sleep(1.0)
                else:
                    with self._lock:
                        self._fallback_errors[channel_name] = f"RSS: {e}"
                    print(f"[{channel_name}] Feed RSS non raggiungibile ({e}), verrà tentato il fallback yt-dlp...")
                    return []
        if root is None:
            if last_err:
                with self._lock:
                    self._fallback_errors[channel_name] = f"RSS: {last_err}"
            return []

        recent_entries = []

        for entry in root.findall("atom:entry", self.atom_ns):
            try:
                published_str = entry.find("atom:published", self.atom_ns).text
                published_dt = datetime.datetime.fromisoformat(published_str)
                if published_dt.tzinfo is None:
                    published_dt = published_dt.replace(tzinfo=datetime.timezone.utc)

                # Filtro temporale 24h
                if not (self.start_time <= published_dt <= self.end_time):
                    continue

                video_id = entry.find("yt:videoId", self.atom_ns).text
                raw_title = entry.find("atom:title", self.atom_ns).text or ""
                media_desc = entry.find("media:group/media:description", self.atom_ns)
                description = media_desc.text if media_desc is not None and media_desc.text else ""

                # Salta gli YouTube Shorts espliciti
                if "#shorts" in raw_title.lower() or "#shorts" in description.lower():
                    continue

                # Verifica durata effettiva (< 180s = Short / clip promozionale) e arricchisci descrizione
                meta = self._get_video_watch_metadata(video_id)
                if meta:
                    dur = meta.get("length_seconds", 0)
                    if 0 < dur < 180:
                        print(f"[{channel_name}] Scartato Short/clip breve ({dur}s): {raw_title[:45]}")
                        continue
                    watch_desc = meta.get("description") or ""
                    if len(watch_desc) > len(description):
                        description = watch_desc

                # Filtro opzionale se forzato
                if self._should_skip_tutorial(channel, raw_title, description):
                    print(f"[{channel_name}] Video scartato da filtro keyword: {raw_title}")
                    continue

                audio_text = self._extract_audio_transcript(video_id, raw_title, description)
                recent_entries.append({
                    "channel_name": channel_name,
                    "channel_handle": channel.get("handle", ""),
                    "video_id": video_id,
                    "raw_title": raw_title,
                    "published": published_str,
                    "is_live": False,
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "audio_text": audio_text
                })
            except Exception:
                pass

        return recent_entries

    def fetch_channel_videos_via_ytdlp(self, channel: Dict[str, str], seen_ids: set) -> List[Dict[str, Any]]:
        """Fallback tramite yt-dlp con client mobile (android/ios) per bypassare i blocchi datacenter/cloud."""
        handle = channel.get("handle")
        channel_name = channel.get("name", "Canale")
        if not handle or not yt_dlp:
            return []

        videos_url = f"https://www.youtube.com/{handle}/videos"
        yt_logger = _SilentYtdlpLogger()
        ydl_opts = {
            "extract_flat": "in_playlist",
            "playlistend": 4,
            "socket_timeout": 10,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "logger": yt_logger,
            "extractor_args": {"youtube": {"player_client": ["android", "ios"]}}
        }

        video_items = []
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(videos_url, download=False)
                entries = info.get("entries", []) if info else []
                if not entries and yt_logger.last_error:
                    with self._lock:
                        self._fallback_errors[channel_name] = yt_logger.last_error
        except Exception as e:
            with self._lock:
                self._fallback_errors[channel_name] = str(e)
            return []

        ydl_video_opts = {
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "socket_timeout": 10,
            "logger": _SilentYtdlpLogger(),
            "extractor_args": {"youtube": {"player_client": ["android", "ios"]}}
        }

        with yt_dlp.YoutubeDL(ydl_video_opts) as ydl_meta:
            for entry in entries:
                if not entry:
                    continue
                video_id = entry.get("id")
                if not video_id or video_id in seen_ids:
                    continue

                vinfo = None
                try:
                    vinfo = ydl_meta.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
                except Exception:
                    pass

                meta = self._get_video_watch_metadata(video_id) if not vinfo else None
                pub_date = (vinfo.get("timestamp") or vinfo.get("upload_date") if vinfo else None) or (meta.get("date") if meta else None)
                dur = (vinfo.get("duration") if vinfo else None) or (meta.get("length_seconds", 0) if meta else 0)
                if 0 < dur < 180:
                    continue

                if not pub_date:
                    continue

                try:
                    if isinstance(pub_date, (int, float)):
                        video_dt = datetime.datetime.fromtimestamp(pub_date, tz=datetime.timezone.utc)
                        pub_str = video_dt.isoformat()
                    elif isinstance(pub_date, str) and len(pub_date) == 8 and pub_date.isdigit():
                        video_dt = datetime.datetime.strptime(pub_date, "%Y%m%d").replace(tzinfo=datetime.timezone.utc)
                        pub_str = video_dt.isoformat()
                    else:
                        dt_str = str(pub_date).replace("Z", "+00:00")
                        video_dt = datetime.datetime.fromisoformat(dt_str)
                        pub_str = str(pub_date)

                    if video_dt.tzinfo is None:
                        video_dt = video_dt.replace(tzinfo=datetime.timezone.utc)

                    if self.start_time <= video_dt <= self.end_time:
                        raw_title = (vinfo.get("title") if vinfo else None) or (meta.get("title") if meta else None) or entry.get("title") or "Video"
                        description = (vinfo.get("description") if vinfo else None) or (meta.get("description") if meta else None) or entry.get("description") or ""

                        if "#shorts" in raw_title.lower() or "#shorts" in description.lower():
                            continue

                        if self._should_skip_tutorial(channel, raw_title, description):
                            continue

                        audio_text = self._extract_audio_transcript(video_id, raw_title, description, is_live=False)
                        video_items.append({
                            "channel_name": channel_name,
                            "channel_handle": handle,
                            "video_id": video_id,
                            "raw_title": raw_title,
                            "published": pub_str,
                            "is_live": False,
                            "url": f"https://www.youtube.com/watch?v={video_id}",
                            "audio_text": audio_text
                        })
                        seen_ids.add(video_id)
                except Exception:
                    continue

        return video_items

    def fetch_channel_streams(self, channel: Dict[str, str], seen_ids: set) -> List[Dict[str, Any]]:
        """Recupera le dirette streaming recenti (Live tab) per il canale con client mobile anti-blocco."""
        handle = channel.get("handle")
        channel_name = channel.get("name", "Canale")
        if not handle or not yt_dlp:
            return []

        stream_url = f"https://www.youtube.com/{handle}/streams"
        yt_logger = _SilentYtdlpLogger()
        ydl_opts = {
            "extract_flat": "in_playlist",
            "playlistend": 3,
            "socket_timeout": 10,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "logger": yt_logger,
            "extractor_args": {"youtube": {"player_client": ["android", "ios"]}}
        }

        stream_items = []
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(stream_url, download=False)
                entries = info.get("entries", []) if info else []
                if not entries and yt_logger.last_error:
                    with self._lock:
                        self._fallback_errors[channel_name] = yt_logger.last_error
        except Exception as e:
            with self._lock:
                self._fallback_errors[channel_name] = str(e)
            return []

        ydl_video_opts = {
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "socket_timeout": 10,
            "logger": _SilentYtdlpLogger(),
            "extractor_args": {"youtube": {"player_client": ["android", "ios"]}}
        }

        with yt_dlp.YoutubeDL(ydl_video_opts) as ydl_meta:
            for entry in entries:
                if not entry:
                    continue
                video_id = entry.get("id")
                if not video_id or video_id in seen_ids:
                    continue

                vinfo = None
                try:
                    vinfo = ydl_meta.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
                except Exception:
                    pass

                meta = self._get_video_watch_metadata(video_id) if not vinfo else None
                pub_date = (vinfo.get("timestamp") or vinfo.get("upload_date") if vinfo else None) or (meta.get("date") if meta else None)
                dur = (vinfo.get("duration") if vinfo else None) or (meta.get("length_seconds", 0) if meta else 0)
                if 0 < dur < 180:
                    continue

                if not pub_date:
                    continue

                try:
                    if isinstance(pub_date, (int, float)):
                        stream_dt = datetime.datetime.fromtimestamp(pub_date, tz=datetime.timezone.utc)
                        pub_str = stream_dt.isoformat()
                    elif isinstance(pub_date, str) and len(pub_date) == 8 and pub_date.isdigit():
                        stream_dt = datetime.datetime.strptime(pub_date, "%Y%m%d").replace(tzinfo=datetime.timezone.utc)
                        pub_str = stream_dt.isoformat()
                    else:
                        dt_str = str(pub_date).replace("Z", "+00:00")
                        stream_dt = datetime.datetime.fromisoformat(dt_str)
                        pub_str = str(pub_date)

                    if stream_dt.tzinfo is None:
                        stream_dt = stream_dt.replace(tzinfo=datetime.timezone.utc)

                    if self.start_time <= stream_dt <= self.end_time:
                        raw_title = (vinfo.get("title") if vinfo else None) or (meta.get("title") if meta else None) or entry.get("title") or "Diretta Streaming"
                        description = (vinfo.get("description") if vinfo else None) or (meta.get("description") if meta else None) or ""

                        if "#shorts" in raw_title.lower():
                            continue

                        if self._should_skip_tutorial(channel, raw_title, description):
                            print(f"[{channel_name}] Live scartata da filtro keyword: {raw_title}")
                            continue

                        audio_text = self._extract_audio_transcript(video_id, raw_title, description, is_live=True)
                        stream_items.append({
                            "channel_name": channel_name,
                            "channel_handle": handle,
                            "video_id": video_id,
                            "raw_title": raw_title,
                            "published": pub_str,
                            "is_live": True,
                            "url": f"https://www.youtube.com/watch?v={video_id}",
                            "audio_text": audio_text
                        })
                        seen_ids.add(video_id)
                except Exception:
                    continue

        return stream_items

    def _clean_description(self, fallback_description: str) -> str:
        """Pulisce la descrizione da sponsor, affiliazioni e link social, preservando nomi degli ospiti e capitoli."""
        lines = (fallback_description or "").splitlines()
        clean_lines = []
        skip_keywords = [
            "patreon", "paypal", "abbonati", "abbonandovi", "tiktok", "instagram",
            "facebook", "telegram", "spotify", "amazon music", "apple podcasts",
            "nordvpn", "scalable capital", "satispay", "finpension", "boardhouse",
            "affiliate", "commissioni", "investire comporta rischi", "performance passata",
            "iscriviti al canale", "campanella", "sostieni", "merchandising",
            "editing:", "miniature:", "channel manager", "twitch.tv", "sconto",
            "codice", "sito ufficiale", "breakingitaly.it"
        ]
        for line in lines:
            l = line.strip()
            if not l:
                continue
            if any(kw in l.lower() for kw in skip_keywords):
                continue
            # Rimuovi timestamp isolati di capitoli ma conserva il testo del capitolo (spesso contiene nomi ospiti e temi)
            l = re.sub(r'^\s*\b\d{1,2}:\d{2}(?::\d{2})?\b\s*[-–—]?\s*', '', l)
            l = re.sub(r'#\w+', '', l)
            if len(l.strip()) > 3:
                clean_lines.append(l.strip())
        return "\n".join(clean_lines)

    @staticmethod
    def _sample_full_transcript(text: str, max_chars: int = MAX_TRANSCRIPT_CHARS) -> str:
        """
        Se la trascrizione rientra in max_chars (~90 minuti di parlato), la restituisce intera.
        Se la supera (es. live di 2-3 ore), campiona 5 blocchi uniformemente distribuiti
        dall'inizio alla fine per non perdere mai ospiti o temi della seconda metà.
        """
        clean = (text or "").strip()
        if len(clean) <= max_chars:
            return clean

        num_chunks = 5
        chunk_size = max_chars // num_chunks
        total_len = len(clean)
        step = (total_len - chunk_size) // (num_chunks - 1)

        segments = []
        for i in range(num_chunks):
            start_idx = i * step
            end_idx = start_idx + chunk_size
            pct = int((start_idx / total_len) * 100)
            segments.append(f"[... Sezione {i + 1}/{num_chunks} (~{pct}% del video) ...]\n{clean[start_idx:end_idx]}")
        return "\n\n".join(segments)

    def _extract_subtitles_via_ytdlp(self, video_id: str) -> str:
        """Secondo estrattore di fallback dei sottotitoli tramite yt-dlp se youtube-transcript-api fallisce."""
        if not yt_dlp:
            return ""
        url = f"https://www.youtube.com/watch?v={video_id}"
        yt_logger = _SilentYtdlpLogger()
        ydl_opts = {
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["it", "en"],
            "socket_timeout": 10,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "logger": yt_logger,
            "extractor_args": {"youtube": {"player_client": ["android", "ios"]}}
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    return ""
                subs = info.get("subtitles") or {}
                auto_subs = info.get("automatic_captions") or {}
                for lang in ["it", "en"]:
                    tracks = subs.get(lang) or auto_subs.get(lang) or []
                    # Cerca formato json3 o srv1/vtt
                    json3_url = next((t.get("url") for t in tracks if t.get("ext") == "json3" and t.get("url")), None)
                    if json3_url:
                        req = urllib.request.Request(json3_url, headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(req, timeout=10) as resp:
                            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                        words = []
                        for ev in data.get("events", []):
                            for seg in ev.get("segs", []):
                                utf8_str = (seg.get("utf8") or "").strip()
                                if utf8_str and utf8_str != "\n":
                                    words.append(utf8_str)
                        joined = " ".join(words)
                        if len(joined) > 100:
                            return joined
        except Exception:
            pass
        return ""

    def _extract_audio_transcript(self, video_id: str, raw_title: str, fallback_description: str, is_live: bool = False) -> str:
        desc_body = self._clean_description(fallback_description)
        transcript_text = ""
        api_err_name = ""

        # 1. Prova recupero trascrizione audio da youtube-transcript-api
        if self.transcript_api:
            try:
                res = self.transcript_api.fetch(video_id, languages=["it", "en"])
                text = " ".join([getattr(item, "text", str(item)) for item in res])
                if len(text.strip()) > 100:
                    transcript_text = text.strip()
            except Exception as e:
                api_err_name = type(e).__name__

        # 2. Fallback via yt-dlp se youtube-transcript-api è stato bloccato o è fallito
        if not transcript_text:
            transcript_text = self._extract_subtitles_via_ytdlp(video_id)

        if transcript_text:
            sampled_transcript = self._sample_full_transcript(transcript_text, max_chars=MAX_TRANSCRIPT_CHARS)
            if desc_body:
                return (
                    f"Titolo: {raw_title}\n"
                    f"Note e descrizione (utili per nomi ospiti, qualifiche e capitoli):\n{desc_body[:3500]}\n\n"
                    f"Trascrizione audio:\n{sampled_transcript}"
                )
            return f"Titolo: {raw_title}\nTrascrizione audio:\n{sampled_transcript}"

        # 3. Fallback sulla sola descrizione pulita (attiverà l'ascolto multimodale diretto in ContentSummarizer)
        err_info = f" ({api_err_name})" if api_err_name else ""
        print(f"[YouTube] Trascrizione testuale non disponibile per {video_id}{err_info}: uso descrizione + ascolto multimodale Gemini.")
        return f"Titolo: {raw_title}\nNote e dettagli:\n{desc_body[:4000]}"

    @staticmethod
    def _normalize_title_key(title: str) -> str:
        import unicodedata
        norm = unicodedata.normalize("NFKD", (title or "").lower())
        ascii_str = "".join(ch for ch in norm if not unicodedata.combining(ch))
        return re.sub(r"[^a-z0-9]+", "", ascii_str)[:60]

    def fetch_channel_all(self, channel: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Recupera sia video caricati sia dirette streaming per un singolo canale in base alla config."""
        channel_name = channel.get("name", "Canale")
        api_error = None

        # 1. Tentativo prioritario con YouTube Data API v3 se la chiave è configurata (Cloud safe, no bot/404)
        if self.api_key:
            try:
                entries = self.fetch_channel_via_api(channel)
                return entries
            except Exception as e:
                api_error = e
                print(f"[{channel_name}] Fallback sui metodi RSS/yt-dlp a causa di errore API: {e}")

        # 2. Fallback su RSS e yt-dlp
        inc_videos = channel.get("include_videos", True)
        inc_streams = channel.get("include_streams", False)
        fallback_error = None

        videos = []
        if inc_videos:
            try:
                videos = self.fetch_channel_videos(channel)
                seen_ids = {v["video_id"] for v in videos}
                if not videos:
                    videos = self.fetch_channel_videos_via_ytdlp(channel, seen_ids)
            except Exception as err:
                fallback_error = err
        else:
            seen_ids = set()

        streams = []
        if inc_streams:
            try:
                streams = self.fetch_channel_streams(channel, seen_ids)
            except Exception as err:
                if not fallback_error:
                    fallback_error = err

        combined = videos + streams
        deduped = []
        seen_titles = set()
        for item in combined:
            tkey = self._normalize_title_key(item.get("raw_title", ""))
            if tkey and tkey in seen_titles:
                continue
            if tkey:
                seen_titles.add(tkey)
            deduped.append(item)

        with self._lock:
            recorded_fb_err = self._fallback_errors.get(channel_name)

        if not deduped and (api_error or fallback_error or recorded_fb_err):
            with self._lock:
                self.channel_errors[channel_name] = str(api_error or fallback_error or recorded_fb_err)

        return deduped

    def fetch_all_recent_audio(self) -> List[Dict[str, Any]]:
        """Recupera tutti i video e le live per i canali configurati con concorrenza moderata anti-throttling."""
        all_entries = []
        with ThreadPoolExecutor(max_workers=2) as executor:
            channel_results = list(executor.map(self.fetch_channel_all, self.channels))

        for channel, entries in zip(self.channels, channel_results):
            if not entries:
                continue
            cname = channel.get("name")
            for entry in entries:
                tipo_str = "LIVE" if entry.get("is_live") else "VIDEO"
                print(f"-> Trovato [{tipo_str}] per {cname}: {entry.get('raw_title')[:55]}...")
                all_entries.append(entry)

        return all_entries
