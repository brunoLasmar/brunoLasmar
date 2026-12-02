import base64
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request

LASTFM_USER = "brun1_"
OUTPUT_PATH = "assets/now-playing.svg"
MAX_RETRIES = 4
RETRY_DELAY = 10

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def detect_valid_mime(raw: bytes) -> str:
    if len(raw) < 1500:
        return ""
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return ""


def download_as_b64(img_url: str) -> str:
    if not img_url or "2a96cbd8b46e442fc41c2b86b821562f" in img_url:
        return ""
    try:
        req = urllib.request.Request(
            img_url,
            headers={
                "User-Agent": HEADERS["User-Agent"],
                "Accept": "image/jpeg,image/png,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            mime = detect_valid_mime(raw)
            if not mime:
                return ""
            return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    except Exception as e:
        print(f"[warn] Falha ao baixar capa: {e}")
        return ""


def clean_title(text: str) -> str:
    cleaned = re.sub(r"\s*[\(\[].*?[\)\]]", "", text).strip()
    return cleaned or text


def primary_artist(artist: str) -> str:
    main = re.split(
        r"\s*(?:,|&|\bfeat\.?\b|\bft\.?\b|\bwith\b)\s*", artist, flags=re.I
    )[0].strip()
    return main or artist


def fetch_deezer_cover(artist: str, track: str, album: str = "") -> str:
    main_artist = primary_artist(artist)
    queries = [
        f"{main_artist} {clean_title(track)}",
        f"{main_artist} {album}" if album else "",
        f"{artist} {clean_title(track)}",
    ]
    for q in dict.fromkeys(q for q in queries if q.strip()):
        try:
            params = urllib.parse.urlencode({"q": q, "limit": 1})
            url = f"https://api.deezer.com/search?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]})
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            items = payload.get("data", [])
            if items and "album" in items[0]:
                cover_url = (
                    items[0]["album"].get("cover_big")
                    or items[0]["album"].get("cover_medium")
                    or items[0]["album"].get("cover")
                )
                b64 = download_as_b64(cover_url)
                if b64:
                    print(f"[ok] Capa encontrada via Deezer ({q})")
                    return b64
        except Exception as e:
            print(f"[warn] Busca Deezer falhou: {e}")
    return ""


def fetch_itunes_cover(artist: str, track: str, album: str = "") -> str:
    main_artist = primary_artist(artist)
    terms = [
        f"{main_artist} {clean_title(track)}",
        f"{main_artist} {album}" if album else "",
    ]
    for term_str in dict.fromkeys(t for t in terms if t.strip()):
        try:
            params = urllib.parse.urlencode(
                {"term": term_str, "media": "music", "entity": "song", "limit": 1}
            )
            url = f"https://itunes.apple.com/search?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]})
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            results = payload.get("results", [])
            if results and results[0].get("artworkUrl100"):
                cover_url = results[0]["artworkUrl100"].replace("100x100bb", "300x300bb")
                b64 = download_as_b64(cover_url)
                if b64:
                    print(f"[ok] Capa encontrada via iTunes ({term_str})")
                    return b64
        except Exception as e:
            print(f"[warn] Busca iTunes falhou: {e}")
    return ""


def fetch_from_lastfm_html(user: str):
    urls = [
        f"https://www.last.fm/user/{user}/partial/recenttracks?ajax=1",
        f"https://www.last.fm/user/{user}",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={**HEADERS, "X-Requested-With": "XMLHttpRequest"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                page = resp.read().decode("utf-8", errors="ignore")
            row_match = re.search(
                r'<tr[^>]*class="[^"]*chartlist-row[^"]*"[^>]*>(.*?)</tr>',
                page,
                re.S,
            )
            if not row_match:
                continue

            row_html = row_match.group(0)
            is_now = "chartlist-row--now-scrobbling" in row_html

            track_match = re.search(
                r'<td[^>]*class="[^"]*chartlist-name[^"]*"[^>]*>.*?<a[^>]*>(.*?)</a>',
                row_html,
                re.S,
            )
            artist_match = re.search(
                r'<td[^>]*class="[^"]*chartlist-artist[^"]*"[^>]*>.*?<a[^>]*>(.*?)</a>',
                row_html,
                re.S,
            )
            img_match = re.search(
                r'<td[^>]*class="[^"]*chartlist-image[^"]*"[^>]*>.*?<img[^>]*src="([^"]+)"',
                row_html,
                re.S,
            )

            track = (
                html.unescape(re.sub(r"<[^>]+>", "", track_match.group(1))).strip()
                if track_match
                else ""
            )
            artist = (
                html.unescape(re.sub(r"<[^>]+>", "", artist_match.group(1))).strip()
                if artist_match
                else ""
            )
            if not track:
                continue

            cover_b64 = ""
            if img_match:
                img_url = re.sub(r"/i/u/[^/]+/", "/i/u/300x300/", img_match.group(1))
                cover_b64 = download_as_b64(img_url)

            return track, artist, "", cover_b64, is_now
        except Exception:
            continue

    return None


def fetch_from_worker_fallback(user: str):
    url = f"https://lastfm-recently-played.jeffreyca.workers.dev/svg?user={urllib.parse.quote(user)}&count=1&width=400"
    req = urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]})
    with urllib.request.urlopen(req, timeout=20) as resp:
        svg_text = resp.read().decode("utf-8", errors="ignore")

    album = ""
    title_match = re.search(r"<title>(.*?)</title>", svg_text, re.S)
    if title_match:
        title_clean = html.unescape(title_match.group(1))
        album_match = re.search(r"\bfrom\s+(.+)$", title_clean, re.M)
        if album_match:
            album = album_match.group(1).strip()

    ignored = {user.lower(), "recently played", "last.fm"}
    raw_texts = re.findall(r"<text[^>]*>(.*?)</text>", svg_text, re.S)
    texts = []
    for t in raw_texts:
        without_title = re.sub(r"<title>.*?</title>", "", t, flags=re.S)
        clean = html.unescape(re.sub(r"<[^>]+>", "", without_title)).strip()
        if clean and clean.lower() not in ignored:
            texts.append(clean)

    if len(texts) < 2:
        raise RuntimeError(f"Não foi possível extrair faixa do fallback. Textos: {texts}")

    track = texts[0]
    artist = texts[1]
    is_now = any("scrobbling" in t.lower() or "now" in t.lower() for t in texts[2:])
    return track, artist, album, "", is_now


def fetch_recent_with_cover(user: str):
    track, artist, album, cover_b64, is_now = "Unknown Track", "Unknown Artist", "", "", False

    for attempt in range(1, MAX_RETRIES + 1):
        print(f"[info] Tentativa {attempt}/{MAX_RETRIES} para obter faixa e capa...")
        result = fetch_from_lastfm_html(user)
        if result is None:
            result = fetch_from_worker_fallback(user)

        track, artist, album, cover_b64, is_now = result
        print(f"[info] Faixa: '{track}' | Artista: '{artist}' | Álbum: '{album}'")

        if not cover_b64:
            cover_b64 = fetch_deezer_cover(artist, track, album)
        if not cover_b64:
            cover_b64 = fetch_itunes_cover(artist, track, album)

        if cover_b64:
            return track, artist, cover_b64, is_now

        if attempt < MAX_RETRIES:
            print(f"[wait] Capa ainda indisponível. Aguardando {RETRY_DELAY}s...")
            time.sleep(RETRY_DELAY)

    return track, artist, "", is_now


def truncate(text: str, max_len: int) -> str:
    return text if len(text) <= max_len else text[: max_len - 1].rstrip() + "…"


def build_svg(track: str, artist: str, cover_b64: str, is_now: bool) -> str:
    safe_track = html.escape(truncate(track, 46))
    safe_artist = html.escape(truncate(artist, 58))
    status_text = "CURRENTLY BUMPING" if is_now else "LAST PLAYED"
    dot_color = "#3fb950" if is_now else "#8b949e"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="840" height="136" viewBox="0 0 840 136" role="img" aria-label="{safe_track} - {safe_artist}">
  <defs>
    <clipPath id="sleeve-clip">
      <rect x="22" y="18" width="100" height="100" rx="6" />
    </clipPath>
    <clipPath id="label-clip">
      <circle cx="116" cy="68" r="16" />
    </clipPath>
  </defs>

  <!-- Card Background -->
  <rect x="0.5" y="0.5" width="839" height="135" rx="10" fill="#161b22" stroke="#30363d" />

  <!-- Spinning Vinyl -->
  <g>
    <animateTransform attributeName="transform" type="rotate" from="0 116 68" to="360 116 68" dur="10s" repeatCount="indefinite" />
    <circle cx="116" cy="68" r="45" fill="#0d1117" stroke="#262c36" stroke-width="1" />
    <circle cx="116" cy="68" r="38" fill="none" stroke="#1c2128" stroke-width="0.9" />
    <circle cx="116" cy="68" r="31" fill="none" stroke="#1c2128" stroke-width="0.9" />
    <circle cx="116" cy="68" r="24" fill="none" stroke="#1c2128" stroke-width="0.9" />
    <image href="{cover_b64}" xlink:href="{cover_b64}" x="100" y="52" width="32" height="32" clip-path="url(#label-clip)" preserveAspectRatio="xMidYMid slice" />
    <circle cx="116" cy="68" r="3.2" fill="#161b22" stroke="#30363d" stroke-width="0.8" />
  </g>

  <!-- Album Sleeve -->
  <rect x="22" y="18" width="100" height="100" rx="6" fill="#21262d" />
  <image href="{cover_b64}" xlink:href="{cover_b64}" x="22" y="18" width="100" height="100" clip-path="url(#sleeve-clip)" preserveAspectRatio="xMidYMid slice" />
  <rect x="22" y="18" width="100" height="100" rx="6" fill="none" stroke="#30363d" stroke-width="1" />

  <!-- Status -->
  <circle cx="190" cy="41" r="3.5" fill="{dot_color}" />
  <text x="201" y="45" fill="#8b949e" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif" font-size="11" font-weight="600" letter-spacing="1.4">{status_text}</text>

  <!-- Track & Artist -->
  <text x="186" y="75" fill="#f0f6fc" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif" font-size="21" font-weight="700">{safe_track}</text>
  <text x="186" y="99" fill="#8b949e" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif" font-size="14" font-weight="400">{safe_artist}</text>

  <!-- Subtle Equalizer -->
  <g fill="#484f58">
    <rect x="796" y="62" width="3" height="14" rx="1.5">
      <animate attributeName="height" values="6;18;8;14;6" dur="1.4s" repeatCount="indefinite" />
      <animate attributeName="y" values="70;58;68;62;70" dur="1.4s" repeatCount="indefinite" />
    </rect>
    <rect x="803" y="56" width="3" height="20" rx="1.5">
      <animate attributeName="height" values="18;7;16;9;18" dur="1.1s" repeatCount="indefinite" />
      <animate attributeName="y" values="58;69;60;67;58" dur="1.1s" repeatCount="indefinite" />
    </rect>
    <rect x="810" y="64" width="3" height="12" rx="1.5">
      <animate attributeName="height" values="9;16;6;15;9" dur="1.6s" repeatCount="indefinite" />
      <animate attributeName="y" values="67;60;70;61;67" dur="1.6s" repeatCount="indefinite" />
    </rect>
  </g>
</svg>
"""


def main():
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    track, artist, cover_b64, is_now = fetch_recent_with_cover(LASTFM_USER)

    if not cover_b64:
        print("[skip] Nenhuma capa válida carregada após todas as tentativas. Mantendo SVG anterior.")
        return

    svg = build_svg(track, artist, cover_b64, is_now)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"[ok] SVG atualizado com capa válida em {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
