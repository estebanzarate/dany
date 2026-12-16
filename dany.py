import argparse
import json
import math
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from http.client import HTTPException
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)
FB_PAGE_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
}
X_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
SITES = {
    "facebook": ("facebook.com", "fb.com", "fb.watch"),
    "x": ("x.com", "twitter.com"),
}
FB_HD_KEYS = ("browser_native_hd_url", "playable_url_quality_hd")
FB_SD_KEYS = ("browser_native_sd_url", "playable_url")
FB_SCRIPT_PATTERN = re.compile(
    r'<script type="application/json"[^>]*>(.*?)</script>', re.DOTALL
)
FB_ID_PATTERN = re.compile(r"(?:/reel/|/videos/(?:[^/?]+/)?|[?&]v=)(\d+)")
FB_RESOLUTION_PATTERN = re.compile(r"[?&]tag=[^&]*?_(\d+p)(?:&|$)")
FB_MPD_NAMESPACE = {"mpd": "urn:mpeg:dash:schema:mpd:2011"}
X_SYNDICATION_URL = "https://cdn.syndication.twimg.com/tweet-result"
X_TWEET_PATTERN = re.compile(r"/status(?:es)?/(\d+)")
X_MEDIA_PATTERN = re.compile(r"/(?:video|photo)/(\d+)")
X_RESOLUTION_PATTERN = re.compile(r"/(\d+x\d+)/")
X_LINK_PATTERN = re.compile(r"https?://\S+")
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
TIMEOUT = 30
CHUNK_SIZE = 64 * 1024
BAR_WIDTH = 30
TITLE_LENGTH = 80
DESCRIPTIONS = {
    "-q hd": "Download video in high quality",
    "-q sd": "Download video in standard quality",
    "-a": "Download only the audio",
    "-t": "Also save the cover image",
    "-s": "Also save the subtitles",
}
MEDIA_EXTENSIONS = (".mp4", ".m4a", ".jpg", ".srt")
INVALID_NAME_PATTERN = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def detect_site(url: str) -> str:
    """Return the name of the supported site that a link belongs to."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if not host:
        raise ValueError("Invalid link: it must start with https://")

    for site, domains in SITES.items():
        if any(host == domain or host.endswith(f".{domain}") for domain in domains):
            return site

    raise ValueError(f"Unsupported site: {host}")


def walk(node: object) -> Iterator[dict]:
    """Yield every dictionary nested inside a decoded JSON value."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


def file_size(url: str, headers: dict[str, str] | None = None) -> str:
    """Return the size of a remote file without downloading it."""
    request = urllib.request.Request(url, headers=headers or {}, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            length = response.headers.get("Content-Length")
    except (OSError, HTTPException):
        return "unknown"

    return f"{int(length) / 1_000_000:.1f} MB" if length else "unknown"


def file_stem(title: str | None, key: str, prefix: str) -> str:
    """Build a file name without extension that is valid on Windows."""
    cleaned = INVALID_NAME_PATTERN.sub(" ", title or "")
    cleaned = " ".join(cleaned.split())[:TITLE_LENGTH].rstrip(". ")
    return f"{cleaned}_{key}" if cleaned else f"{prefix}_{key}"


def custom_stem(name: str) -> str:
    """Build a Windows-safe file name without extension from the user's input."""
    path = Path(name)
    if path.suffix.lower() in MEDIA_EXTENSIONS:
        name = name[: -len(path.suffix)]

    cleaned = " ".join(INVALID_NAME_PATTERN.sub(" ", name).split()).rstrip(". ")
    if not cleaned:
        raise ValueError("Invalid file name")

    return cleaned


def short_title(title: str | None) -> str:
    """Return a single-line title cut to a displayable length."""
    text = " ".join((title or "not available").split())
    return f"{text[:TITLE_LENGTH]}..." if len(text) > TITLE_LENGTH else text


def format_duration(seconds: int | None) -> str:
    """Return a duration as minutes and seconds."""
    return f"{seconds // 60}:{seconds % 60:02}" if seconds else "unknown"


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


def save(url: str, path: Path, headers: dict[str, str] | None = None) -> None:
    """Download a file, keeping the target path only if it is complete."""
    partial = path.with_name(path.name + ".part")
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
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


def save_all(
    targets: list[tuple[str, Path]], headers: dict[str, str] | None = None
) -> list[Path]:
    """Download every (url, path) pair and return the saved paths."""
    for url, path in targets:
        save(url, path, headers)

    return [path for _, path in targets]


def print_option(option: str, available: str, size: str = "") -> None:
    """Print one row of the options summary."""
    row = f"{option:<8}{DESCRIPTIONS[option]:<36}{available:<17}{size}"
    print(row.rstrip())


def fb_fetch_page(url: str) -> tuple[str, str]:
    """Return the final URL after redirects and the page HTML."""
    request = urllib.request.Request(url, headers=FB_PAGE_HEADERS)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.url, response.read().decode("utf-8", errors="replace")


def fb_media_urls(node: dict) -> Iterator[tuple[str, str]]:
    """Yield (quality, url) pairs for the media fields of a dictionary."""
    for quality, keys in (("hd", FB_HD_KEYS), ("sd", FB_SD_KEYS)):
        for key in keys:
            if isinstance(node.get(key), str):
                yield quality, node[key]

    if isinstance(node.get("progressive_url"), str):
        metadata = node.get("metadata") or {}
        quality = "hd" if metadata.get("quality") == "HD" else "sd"
        yield quality, node["progressive_url"]


def fb_video_nodes(html: str, video_id: str) -> Iterator[dict]:
    """Yield the page dictionaries that describe the requested video."""
    for match in FB_SCRIPT_PATTERN.finditer(html):
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue

        for node in walk(data):
            if video_id in (node.get("id"), node.get("videoId")):
                yield node


def fb_find_media(html: str, video_id: str) -> dict[str, str]:
    """Return the media URLs of the requested video, indexed by quality."""
    found: dict[str, str] = {}
    for node in fb_video_nodes(html, video_id):
        for child in walk(node):
            for quality, url in fb_media_urls(child):
                found.setdefault(quality, url)

    return found


def fb_find_video_url(html: str, video_id: str, quality: str = "hd") -> str | None:
    """Return the media URL of the preferred quality, or the other one."""
    found = fb_find_media(html, video_id)
    fallback = "sd" if quality == "hd" else "hd"
    return found.get(quality) or found.get(fallback)


def fb_descendants(html: str, video_id: str) -> Iterator[dict]:
    """Yield every dictionary found within the requested video's data."""
    for node in fb_video_nodes(html, video_id):
        yield from walk(node)


def fb_find_audio_url(html: str, video_id: str) -> str | None:
    """Return the URL of the highest bitrate audio track in the DASH manifest."""
    tracks: list[tuple[int, str]] = []
    for node in fb_descendants(html, video_id):
        manifest = node.get("dash_manifest_xml_string") or node.get("manifest_xml")
        if not isinstance(manifest, str):
            continue

        root = ElementTree.fromstring(manifest)
        for track in root.iterfind(".//mpd:Representation", FB_MPD_NAMESPACE):
            url = track.findtext("mpd:BaseURL", namespaces=FB_MPD_NAMESPACE)
            if url and track.get("mimeType", "").startswith("audio/"):
                tracks.append((int(track.get("bandwidth", 0)), url))

    return max(tracks)[1] if tracks else None


def fb_find_title(html: str, video_id: str) -> str | None:
    """Return the video title, or its post description if it has no title."""
    for node in fb_video_nodes(html, video_id):
        if isinstance(node.get("name"), str) and node["name"].strip():
            return node["name"]

    for node in fb_descendants(html, video_id):
        message = node.get("message")
        if isinstance(message, dict) and message.get("text"):
            return message["text"]

    return None


def fb_find_thumbnail_url(html: str, video_id: str) -> str | None:
    """Return the URL of the video cover image."""
    nodes = list(fb_descendants(html, video_id))
    for node in nodes:
        image = (node.get("preferred_thumbnail") or {}).get("image") or {}
        if image.get("uri"):
            return image["uri"]

    for node in nodes:
        image = node.get("thumbnailImage") or {}
        if image.get("uri"):
            return image["uri"]

    return None


def fb_find_subtitles(html: str, video_id: str) -> dict[str, str]:
    """Return the subtitle URLs of the video, indexed by locale."""
    found: dict[str, str] = {}
    default = None
    for node in fb_descendants(html, video_id):
        for caption in node.get("video_available_captions_locales") or []:
            if caption.get("captions_url"):
                found.setdefault(caption.get("locale", "und"), caption["captions_url"])
        default = default or node.get("captions_url")

    if not found and default:
        found["und"] = default

    return found


def fb_find_duration(html: str, video_id: str) -> int | None:
    """Return the video duration in seconds."""
    for node in fb_descendants(html, video_id):
        if node.get("playable_duration_in_ms"):
            return round(node["playable_duration_in_ms"] / 1000)
        if node.get("length_in_second"):
            return round(node["length_in_second"])

    return None


def fb_inspect(url: str) -> None:
    """Print what Facebook returns for a link and save it for analysis."""
    final_url, html = fb_fetch_page(url)
    print(f"Final URL: {final_url}")
    print(f"Page size: {len(html)} characters")

    match = FB_ID_PATTERN.search(final_url)
    video_id = match.group(1) if match else None
    print(f"Video ID: {video_id or 'not found'}")

    nodes = list(fb_video_nodes(html, video_id)) if video_id else []
    if not nodes:
        path = Path("facebook_page.html")
        path.write_text(html, encoding="utf-8")
        print(f"No video data found. Page saved: {path}")
        return

    fields = sorted({key for node in nodes for child in walk(node) for key in child})
    print(f"Fields ({len(fields)}): {', '.join(fields)}")
    for quality, media_url in fb_find_media(html, video_id).items():
        print(f"Media {quality.upper()}: {media_url}")

    path = Path(f"facebook_{video_id}.json")
    path.write_text(json.dumps(nodes, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Data saved: {path}")


def fb_load_video(url: str) -> tuple[str, str]:
    """Return the page HTML and the video ID behind a Facebook link."""
    final_url, html = fb_fetch_page(url)
    if "/login" in final_url:
        raise RuntimeError("Facebook requires a login for this video")

    match = FB_ID_PATTERN.search(final_url)
    if not match:
        raise RuntimeError(f"No video ID found in {final_url}")

    return html, match.group(1)


def fb_list_options(url: str) -> None:
    """Print a summary of what can be downloaded from a Facebook video."""
    html, video_id = fb_load_video(url)
    media = fb_find_media(html, video_id)
    audio_url = fb_find_audio_url(html, video_id)
    if not media and not audio_url:
        raise RuntimeError(f"No media URL found for video {video_id}")

    print(f"Title:     {short_title(fb_find_title(html, video_id))}")
    print(f"Duration:  {format_duration(fb_find_duration(html, video_id))}")
    print(f"\n{'Option':<8}{'Description':<36}{'Available':<17}Size")

    for quality in ("hd", "sd"):
        media_url = media.get(quality)
        if not media_url:
            print_option(f"-q {quality}", "no")
            continue
        resolution = FB_RESOLUTION_PATTERN.search(media_url)
        status = f"yes ({resolution.group(1)})" if resolution else "yes"
        print_option(f"-q {quality}", status, file_size(media_url))

    if audio_url:
        print_option("-a", "yes (M4A)", file_size(audio_url))
    else:
        print_option("-a", "no")

    thumbnail = "yes (JPG)" if fb_find_thumbnail_url(html, video_id) else "no"
    print_option("-t", thumbnail)

    locales = ", ".join(fb_find_subtitles(html, video_id))
    print_option("-s", f"yes ({locales})" if locales else "no subtitles")


def fb_download(options: argparse.Namespace) -> list[Path]:
    """Download the requested files of a Facebook video and return their paths."""
    html, video_id = fb_load_video(options.url)
    if options.audio:
        media_url, extension = fb_find_audio_url(html, video_id), "m4a"
    else:
        media_url = fb_find_video_url(html, video_id, options.quality or "hd")
        extension = "mp4"
    if not media_url:
        raise RuntimeError(f"No media URL found for video {video_id}")

    if options.filename is not None:
        stem = custom_stem(options.filename)
    else:
        title = fb_find_title(html, video_id) if options.name else None
        stem = file_stem(title, video_id, "facebook")
    options.output.mkdir(parents=True, exist_ok=True)

    targets = [(media_url, options.output / f"{stem}.{extension}")]
    if options.thumbnail:
        thumbnail_url = fb_find_thumbnail_url(html, video_id)
        if thumbnail_url:
            targets.append((thumbnail_url, options.output / f"{stem}.jpg"))
        else:
            print("No thumbnail available", file=sys.stderr)

    if options.subtitles:
        subtitles = fb_find_subtitles(html, video_id)
        if not subtitles:
            print("No subtitles available", file=sys.stderr)
        for locale, subtitle_url in subtitles.items():
            targets.append((subtitle_url, options.output / f"{stem}.{locale}.srt"))

    return save_all(targets)


def to_radix(value: float, radix: int) -> str:
    """Convert a positive float to a string the way JavaScript does."""
    integer = math.floor(value)
    fraction = value - integer
    delta = max(0.5 * (math.nextafter(value, math.inf) - value), math.nextafter(0.0, 1.0))
    digits: list[str] = []

    if fraction >= delta:
        while True:
            fraction *= radix
            delta *= radix
            digit = int(fraction)
            digits.append(DIGITS[digit])
            fraction -= digit

            if fraction > 0.5 or (fraction == 0.5 and digit & 1):
                if fraction + delta > 1:
                    while True:
                        if not digits:
                            integer += 1
                            break
                        last = DIGITS.index(digits.pop())
                        if last + 1 < radix:
                            digits.append(DIGITS[last + 1])
                            break
                    break

            if fraction < delta:
                break

    whole = int(integer)
    text = ""
    while True:
        whole, remainder = divmod(whole, radix)
        text = DIGITS[remainder] + text
        if whole == 0:
            break

    return f"{text}.{''.join(digits)}" if digits else text


def make_token(tweet_id: str) -> str:
    """Build the token that the syndication endpoint expects for a tweet."""
    value = int(tweet_id) / 1e15 * math.pi
    return to_radix(value, 36).replace("0", "").replace(".", "")


def x_parse_link(url: str) -> tuple[str, int]:
    """Return the tweet ID and the media position found in a link."""
    path = urllib.parse.urlparse(url).path
    tweet = X_TWEET_PATTERN.search(path)
    if not tweet:
        raise ValueError("No tweet ID found in the link")

    media = X_MEDIA_PATTERN.search(path)
    index = int(media.group(1)) if media else 1
    if index < 1:
        raise ValueError("Invalid media position in the link")

    return tweet.group(1), index


def x_fetch_tweet(tweet_id: str) -> dict:
    """Return the public data of a tweet."""
    query = urllib.parse.urlencode(
        {"id": tweet_id, "lang": "en", "token": make_token(tweet_id)}
    )
    request = urllib.request.Request(f"{X_SYNDICATION_URL}?{query}", headers=X_HEADERS)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = json.load(response)

    if not data or data.get("__typename") == "TweetTombstone":
        raise RuntimeError("The tweet is unavailable, deleted or age-restricted")

    return data


def x_find_media(data: dict, index: int) -> dict:
    """Return the media item at the given position, which must be a video."""
    items = data.get("mediaDetails") or []
    if not items:
        raise RuntimeError("The tweet has no media")
    if index > len(items):
        raise RuntimeError(f"The tweet has {len(items)} media item(s), not {index}")

    item = items[index - 1]
    if not item.get("video_info"):
        raise RuntimeError(f"Media {index} is not a video")

    return item


def x_video_variants(item: dict) -> list[tuple[int, str]]:
    """Return the (bitrate, url) pairs of the MP4 files, lowest bitrate first."""
    variants = item["video_info"].get("variants") or []
    return sorted(
        (int(variant.get("bitrate") or 0), variant["url"])
        for variant in variants
        if variant.get("content_type") == "video/mp4" and variant.get("url")
    )


def x_pick_variant(variants: list[tuple[int, str]], quality: str) -> str:
    """Return the URL of the highest or lowest bitrate variant."""
    return variants[-1][1] if quality == "hd" else variants[0][1]


def x_find_title(data: dict) -> str | None:
    """Return the tweet text without links."""
    text = X_LINK_PATTERN.sub("", data.get("text") or "")
    return " ".join(text.split()) or None


def x_inspect(url: str) -> None:
    """Print what X returns for a link and save it for analysis."""
    tweet_id, index = x_parse_link(url)
    print(f"Tweet ID: {tweet_id}")
    print(f"Media position: {index}")
    print(f"Token: {make_token(tweet_id)}")

    data = x_fetch_tweet(tweet_id)
    print(f"Fields ({len(data)}): {', '.join(sorted(data))}")
    print(f"Media items: {len(data.get('mediaDetails') or [])}")

    path = Path(f"x_{tweet_id}.json")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Data saved: {path}")


def x_load_video(url: str) -> tuple[str, int, dict, dict, list[tuple[int, str]]]:
    """Return the tweet ID, media position, tweet data, video item and variants."""
    tweet_id, index = x_parse_link(url)
    data = x_fetch_tweet(tweet_id)
    item = x_find_media(data, index)
    variants = x_video_variants(item)
    if not variants:
        raise RuntimeError("No MP4 files found for this video")

    return tweet_id, index, data, item, variants


def x_list_options(url: str) -> None:
    """Print a summary of what can be downloaded from an X video."""
    _, _, data, item, variants = x_load_video(url)
    author = (data.get("user") or {}).get("screen_name")
    milliseconds = item["video_info"].get("duration_millis")

    print(f"Author:    {f'@{author}' if author else 'unknown'}")
    print(f"Title:     {short_title(x_find_title(data))}")
    print(f"Duration:  {format_duration(round(milliseconds / 1000) if milliseconds else None)}")
    print(f"\n{'Option':<8}{'Description':<36}{'Available':<17}Size")

    best, worst = variants[-1][1], variants[0][1]
    for quality, media_url in (("hd", best), ("sd", worst)):
        if quality == "sd" and best == worst:
            print_option("-q sd", "same as hd")
            continue
        resolution = X_RESOLUTION_PATTERN.search(media_url)
        status = f"yes ({resolution.group(1)})" if resolution else "yes"
        print_option(f"-q {quality}", status, file_size(media_url, X_HEADERS))

    print_option("-t", "yes (JPG)" if item.get("media_url_https") else "no")


def x_download(options: argparse.Namespace) -> list[Path]:
    """Download the requested files of an X video and return their paths."""
    tweet_id, index, data, item, variants = x_load_video(options.url)
    video_url = x_pick_variant(variants, options.quality or "hd")
    key = tweet_id if index == 1 else f"{tweet_id}_{index}"
    if options.filename is not None:
        stem = custom_stem(options.filename)
    else:
        stem = file_stem(x_find_title(data) if options.name else None, key, "x")

    options.output.mkdir(parents=True, exist_ok=True)
    targets = [(video_url, options.output / f"{stem}.mp4")]
    if options.thumbnail:
        if item.get("media_url_https"):
            targets.append((item["media_url_https"], options.output / f"{stem}.jpg"))
        else:
            print("No thumbnail available", file=sys.stderr)

    return save_all(targets, X_HEADERS)


HANDLERS = {
    "facebook": (fb_inspect, fb_list_options, fb_download),
    "x": (x_inspect, x_list_options, x_download),
}


def parse_args() -> argparse.Namespace:
    """Parse the command line arguments."""
    parser = argparse.ArgumentParser(description="Download videos from Facebook and X.")
    parser.add_argument("url", help="link to the video or post")
    parser.add_argument("-i", dest="info", action="store_true", help="show page data only")
    parser.add_argument("-l", dest="list", action="store_true", help="list available options")
    media = parser.add_mutually_exclusive_group()
    media.add_argument("-q", dest="quality", choices=("hd", "sd"), help="video quality")
    media.add_argument(
        "-a", dest="audio", action="store_true", help="audio only (M4A, Facebook only)"
    )
    parser.add_argument("-o", dest="output", type=Path, default=Path("."), help="output folder")
    naming = parser.add_mutually_exclusive_group()
    naming.add_argument("-n", dest="name", action="store_true", help="name files by title or text")
    naming.add_argument("-f", dest="filename", help="custom file name")
    parser.add_argument("-t", dest="thumbnail", action="store_true", help="save the thumbnail")
    parser.add_argument(
        "-s", dest="subtitles", action="store_true", help="save the subtitles (Facebook only)"
    )
    return parser.parse_args()


def main() -> int:
    """Run the command line interface and return the exit code."""
    options = parse_args()

    try:
        site = detect_site(options.url)
        if site == "x" and (options.audio or options.subtitles):
            raise ValueError("-a and -s are only available for Facebook links")

        inspect, list_options, download = HANDLERS[site]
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
