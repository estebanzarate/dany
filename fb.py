import argparse
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from http.client import HTTPException
from pathlib import Path

PAGE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
}
HD_KEYS = ("browser_native_hd_url", "playable_url_quality_hd")
SD_KEYS = ("browser_native_sd_url", "playable_url")
SCRIPT_PATTERN = re.compile(
    r'<script type="application/json"[^>]*>(.*?)</script>', re.DOTALL
)
ID_PATTERN = re.compile(r"(?:/reel/|/videos/(?:[^/?]+/)?|[?&]v=)(\d+)")
RESOLUTION_PATTERN = re.compile(r"[?&]tag=[^&]*?_(\d+p)(?:&|$)")
TIMEOUT = 30
CHUNK_SIZE = 64 * 1024
BAR_WIDTH = 30
DESCRIPTIONS = {
    "-q hd": "Download video in high quality",
    "-q sd": "Download video in standard quality",
    "-a": "Download only the audio",
    "-t": "Also save the cover image",
    "-s": "Also save the subtitles",
}
TITLE_LENGTH = 80
MEDIA_EXTENSIONS = (".mp4", ".m4a", ".jpg", ".srt")
MPD_NAMESPACE = {"mpd": "urn:mpeg:dash:schema:mpd:2011"}
INVALID_NAME_PATTERN = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def fetch_page(url: str) -> tuple[str, str]:
    """Return the final URL after redirects and the page HTML."""
    request = urllib.request.Request(url, headers=PAGE_HEADERS)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.url, response.read().decode("utf-8", errors="replace")


def walk(node: object) -> Iterator[dict]:
    """Yield every dictionary nested inside a decoded JSON value."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


def media_urls(node: dict) -> Iterator[tuple[str, str]]:
    """Yield (quality, url) pairs for the media fields of a dictionary."""
    for quality, keys in (("hd", HD_KEYS), ("sd", SD_KEYS)):
        for key in keys:
            if isinstance(node.get(key), str):
                yield quality, node[key]

    if isinstance(node.get("progressive_url"), str):
        metadata = node.get("metadata") or {}
        quality = "hd" if metadata.get("quality") == "HD" else "sd"
        yield quality, node["progressive_url"]


def video_nodes(html: str, video_id: str) -> Iterator[dict]:
    """Yield the page dictionaries that describe the requested video."""
    for match in SCRIPT_PATTERN.finditer(html):
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue

        for node in walk(data):
            if video_id in (node.get("id"), node.get("videoId")):
                yield node


def find_media(html: str, video_id: str) -> dict[str, str]:
    """Return the media URLs of the requested video, indexed by quality."""
    found: dict[str, str] = {}
    for node in video_nodes(html, video_id):
        for child in walk(node):
            for quality, url in media_urls(child):
                found.setdefault(quality, url)

    return found


def find_video_url(html: str, video_id: str, quality: str = "hd") -> str | None:
    """Return the media URL of the preferred quality, or the other one."""
    found = find_media(html, video_id)
    fallback = "sd" if quality == "hd" else "hd"
    return found.get(quality) or found.get(fallback)


def descendants(html: str, video_id: str) -> Iterator[dict]:
    """Yield every dictionary found within the requested video's data."""
    for node in video_nodes(html, video_id):
        yield from walk(node)


def find_audio_url(html: str, video_id: str) -> str | None:
    """Return the URL of the highest bitrate audio track in the DASH manifest."""
    tracks: list[tuple[int, str]] = []
    for node in descendants(html, video_id):
        manifest = node.get("dash_manifest_xml_string") or node.get("manifest_xml")
        if not isinstance(manifest, str):
            continue

        root = ElementTree.fromstring(manifest)
        for track in root.iterfind(".//mpd:Representation", MPD_NAMESPACE):
            url = track.findtext("mpd:BaseURL", namespaces=MPD_NAMESPACE)
            if url and track.get("mimeType", "").startswith("audio/"):
                tracks.append((int(track.get("bandwidth", 0)), url))

    return max(tracks)[1] if tracks else None


def find_title(html: str, video_id: str) -> str | None:
    """Return the video title, or its post description if it has no title."""
    for node in video_nodes(html, video_id):
        if isinstance(node.get("name"), str) and node["name"].strip():
            return node["name"]

    for node in descendants(html, video_id):
        message = node.get("message")
        if isinstance(message, dict) and message.get("text"):
            return message["text"]

    return None


def find_thumbnail_url(html: str, video_id: str) -> str | None:
    """Return the URL of the video cover image."""
    nodes = list(descendants(html, video_id))
    for node in nodes:
        image = (node.get("preferred_thumbnail") or {}).get("image") or {}
        if image.get("uri"):
            return image["uri"]

    for node in nodes:
        image = node.get("thumbnailImage") or {}
        if image.get("uri"):
            return image["uri"]

    return None


def find_subtitles(html: str, video_id: str) -> dict[str, str]:
    """Return the subtitle URLs of the video, indexed by locale."""
    found: dict[str, str] = {}
    default = None
    for node in descendants(html, video_id):
        for caption in node.get("video_available_captions_locales") or []:
            if caption.get("captions_url"):
                found.setdefault(caption.get("locale", "und"), caption["captions_url"])
        default = default or node.get("captions_url")

    if not found and default:
        found["und"] = default

    return found


def find_duration(html: str, video_id: str) -> int | None:
    """Return the video duration in seconds."""
    for node in descendants(html, video_id):
        if node.get("playable_duration_in_ms"):
            return round(node["playable_duration_in_ms"] / 1000)
        if node.get("length_in_second"):
            return round(node["length_in_second"])

    return None


def file_size(url: str) -> str:
    """Return the size of a remote file without downloading it."""
    request = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            length = response.headers.get("Content-Length")
    except (OSError, HTTPException):
        return "unknown"

    return f"{int(length) / 1_000_000:.1f} MB" if length else "unknown"


def file_stem(title: str | None, video_id: str) -> str:
    """Build a file name without extension that is valid on Windows."""
    cleaned = INVALID_NAME_PATTERN.sub(" ", title or "")
    cleaned = " ".join(cleaned.split())[:TITLE_LENGTH].rstrip(". ")
    return f"{cleaned}_{video_id}" if cleaned else f"facebook_{video_id}"


def custom_stem(name: str) -> str:
    """Build a Windows-safe file name without extension from the user's input."""
    path = Path(name)
    if path.suffix.lower() in MEDIA_EXTENSIONS:
        name = name[: -len(path.suffix)]

    cleaned = " ".join(INVALID_NAME_PATTERN.sub(" ", name).split()).rstrip(". ")
    if not cleaned:
        raise ValueError("Invalid file name")

    return cleaned


def show_progress(done: int, total: int) -> None:
    """Draw the download progress on a single terminal line."""
    megabytes = done / 1_000_000
    if total:
        ratio = min(done / total, 1)
        filled = int(ratio * BAR_WIDTH)
        bar = "#" * filled + "-" * (BAR_WIDTH - filled)
        text = f"[{bar}] {ratio:4.0%} {megabytes:.1f} MB"
    else:
        text = f"{megabytes:.1f} MB"

    print(f"\r{text}", end="", file=sys.stderr, flush=True)


def save(url: str, path: Path) -> None:
    """Download a file, keeping the target path only if it is complete."""
    partial = path.with_name(path.name + ".part")
    with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        with partial.open("wb") as file:
            while chunk := response.read(CHUNK_SIZE):
                file.write(chunk)
                done += len(chunk)
                show_progress(done, total)
        print(file=sys.stderr)

    if total and done != total:
        raise OSError("Incomplete download")

    partial.replace(path)


def inspect(url: str) -> None:
    """Print what Facebook returns for a link and save it for analysis."""
    final_url, html = fetch_page(url)
    print(f"Final URL: {final_url}")
    print(f"Page size: {len(html)} characters")

    match = ID_PATTERN.search(final_url)
    video_id = match.group(1) if match else None
    print(f"Video ID: {video_id or 'not found'}")

    nodes = list(video_nodes(html, video_id)) if video_id else []
    if not nodes:
        path = Path("facebook_page.html")
        path.write_text(html, encoding="utf-8")
        print(f"No video data found. Page saved: {path}")
        return

    fields = sorted({key for node in nodes for child in walk(node) for key in child})
    print(f"Fields ({len(fields)}): {', '.join(fields)}")
    for quality, media_url in find_media(html, video_id).items():
        print(f"Media {quality.upper()}: {media_url}")

    path = Path(f"facebook_{video_id}.json")
    path.write_text(json.dumps(nodes, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Data saved: {path}")


def load_video(url: str) -> tuple[str, str]:
    """Return the page HTML and the video ID behind a Facebook link."""
    final_url, html = fetch_page(url)
    if "/login" in final_url:
        raise RuntimeError("Facebook requires a login for this video")

    match = ID_PATTERN.search(final_url)
    if not match:
        raise RuntimeError(f"No video ID found in {final_url}")

    return html, match.group(1)


def print_option(option: str, available: str, size: str = "") -> None:
    """Print one row of the options summary."""
    row = f"{option:<8}{DESCRIPTIONS[option]:<36}{available:<17}{size}"
    print(row.rstrip())


def list_options(url: str) -> None:
    """Print a summary of what can be downloaded from a video."""
    html, video_id = load_video(url)
    media = find_media(html, video_id)
    audio_url = find_audio_url(html, video_id)
    if not media and not audio_url:
        raise RuntimeError(f"No media URL found for video {video_id}")

    title = " ".join((find_title(html, video_id) or "not available").split())
    if len(title) > TITLE_LENGTH:
        title = f"{title[:TITLE_LENGTH]}..."
    duration = find_duration(html, video_id)

    print(f"Title:     {title}")
    print(f"Duration:  {f'{duration // 60}:{duration % 60:02}' if duration else 'unknown'}")
    print(f"\n{'Option':<8}{'Description':<36}{'Available':<17}Size")

    for quality in ("hd", "sd"):
        media_url = media.get(quality)
        if not media_url:
            print_option(f"-q {quality}", "no")
            continue
        resolution = RESOLUTION_PATTERN.search(media_url)
        status = f"yes ({resolution.group(1)})" if resolution else "yes"
        print_option(f"-q {quality}", status, file_size(media_url))

    if audio_url:
        print_option("-a", "yes (M4A)", file_size(audio_url))
    else:
        print_option("-a", "no")

    thumbnail = "yes (JPG)" if find_thumbnail_url(html, video_id) else "no"
    print_option("-t", thumbnail)

    locales = ", ".join(find_subtitles(html, video_id))
    print_option("-s", f"yes ({locales})" if locales else "no subtitles")


def download(options: argparse.Namespace) -> list[Path]:
    """Download the requested files of a Facebook video and return their paths."""
    html, video_id = load_video(options.url)
    if options.audio:
        media_url, extension = find_audio_url(html, video_id), "m4a"
    else:
        media_url = find_video_url(html, video_id, options.quality or "hd")
        extension = "mp4"
    if not media_url:
        raise RuntimeError(f"No media URL found for video {video_id}")

    if options.filename is not None:
        stem = custom_stem(options.filename)
    else:
        title = find_title(html, video_id) if options.name else None
        stem = file_stem(title, video_id)
    options.output.mkdir(parents=True, exist_ok=True)

    targets = [(media_url, options.output / f"{stem}.{extension}")]
    if options.thumbnail:
        thumbnail_url = find_thumbnail_url(html, video_id)
        if thumbnail_url:
            targets.append((thumbnail_url, options.output / f"{stem}.jpg"))
        else:
            print("No thumbnail available", file=sys.stderr)

    if options.subtitles:
        subtitles = find_subtitles(html, video_id)
        if not subtitles:
            print("No subtitles available", file=sys.stderr)
        for locale, subtitle_url in subtitles.items():
            targets.append((subtitle_url, options.output / f"{stem}.{locale}.srt"))

    for url, path in targets:
        save(url, path)

    return [path for _, path in targets]


def parse_args() -> argparse.Namespace:
    """Parse the command line arguments."""
    parser = argparse.ArgumentParser(description="Download Facebook videos.")
    parser.add_argument("url", help="link to the video")
    parser.add_argument("-i", dest="info", action="store_true", help="show page data only")
    parser.add_argument("-l", dest="list", action="store_true", help="list available options")
    media = parser.add_mutually_exclusive_group()
    media.add_argument("-q", dest="quality", choices=("hd", "sd"), help="video quality")
    media.add_argument("-a", dest="audio", action="store_true", help="audio only (M4A)")
    parser.add_argument("-o", dest="output", type=Path, default=Path("."), help="output folder")
    naming = parser.add_mutually_exclusive_group()
    naming.add_argument("-n", dest="name", action="store_true", help="name files by title")
    naming.add_argument("-f", dest="filename", help="custom file name")
    parser.add_argument("-t", dest="thumbnail", action="store_true", help="save the thumbnail")
    parser.add_argument("-s", dest="subtitles", action="store_true", help="save the subtitles")
    return parser.parse_args()


def main() -> int:
    """Run the command line interface and return the exit code."""
    options = parse_args()

    try:
        if options.info:
            inspect(options.url)
            return 0
        if options.list:
            list_options(options.url)
            return 0
        paths = download(options)
    except (OSError, HTTPException, RuntimeError, ValueError, ElementTree.ParseError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    for path in paths:
        print(f"Saved: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())