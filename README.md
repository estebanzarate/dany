# dany.py

Command line tool to download public videos from Facebook, X and YouTube on Windows and Linux. It only uses the Python standard library.

## Requirements

- Python 3.10 or newer
- FFmpeg (optional): only needed to download YouTube videos above 360p, because YouTube delivers video and audio separately at higher qualities and FFmpeg merges them

No additional Python packages are needed. On Linux, use `python3` instead of `python` if required.

To install FFmpeg on Windows:

```bash
winget install Gyan.FFmpeg
```

Open a new terminal afterwards.

## Supported sites

| Site | Links |
|---|---|
| Facebook | `facebook.com` (share links, reels, videos), `fb.watch` |
| X | `x.com`, `twitter.com` |
| YouTube | `youtube.com` (watch, shorts, live, embed), `youtu.be` |

The site is detected from the link.

## Usage

```bash
python dany.py [options] "<url>"
```

Keep the URL between quotes.

## Options

| Option | Description | Sites |
|---|---|---|
| `-h` | Show the help message | All |
| `-l` | List what is available for a video, with sizes, without downloading | All |
| `-q <quality>` | Choose the quality (see below) | All |
| `-a` | Download only the audio (M4A) | Facebook, YouTube |
| `-t` | Also save the cover image (JPG) | All |
| `-s` | Also save the subtitles (SRT), if the video has them | Facebook |
| `-o <folder>` | Output folder, created if it does not exist (default: current folder) | All |
| `-n` | Name the files after the video title or the post text | All |
| `-f <name>` | Use a custom file name, without extension | All |
| `-i` | Show the raw data returned by the site and save it for troubleshooting | All |

`-q` cannot be combined with `-a`, and `-n` cannot be combined with `-f`.

### Quality

- **Facebook and X:** `-q hd` or `-q sd` (default: `hd`).
- **YouTube:** `-q best` (default) or a maximum height such as `-q 720`. Use `-l` to see the available heights.

On YouTube, qualities that need FFmpeg are marked in the `-l` output. Without FFmpeg, the tool downloads the best quality that already includes audio, usually 360p, and shows a notice.

## Examples

See what a video offers:

```bash
python dany.py -l "https://youtu.be/81FszKwDi7c"
```

Download a YouTube video in 720p or lower:

```bash
python dany.py -q 720 "https://youtu.be/81FszKwDi7c"
```

Download a Facebook video in standard quality:

```bash
python dany.py -q sd "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

Download an X video with its cover image, in a folder, with a custom name:

```bash
python dany.py -t -o videos -f clip "https://x.com/user/status/1234567890/video/1"
```

Download only the audio of a YouTube video:

```bash
python dany.py -a "https://youtu.be/81FszKwDi7c"
```

## File names

By default, files are named `facebook_<video_id>`, `x_<post_id>` or `youtube_<video_id>`. Existing files with the same name are overwritten.

If an X post has several videos, the number at the end of the link (`/video/2`) selects which one to download. Without it, the first one is used.

## How it works

- **Facebook:** reads the video page and looks for the media addresses in its embedded data.
- **X:** queries the public endpoint that X uses to embed posts on other websites, which returns the post text and the MP4 files.
- **YouTube:** requests the list of streams from the internal player API using the client of a visionOS device, which does not require JavaScript or verification tokens. Files are downloaded in 10 MB ranges.

## Limitations

- Videos that require a login are not supported.
- On X, deleted, restricted or age-restricted posts are not available.
- On YouTube, private, age-restricted, made-for-kids videos and live streams are not supported. Only MP4 streams are used, so formats offered only as WebM (usually 4K) are skipped. Subtitles are not available.
- All methods depend on how each site works internally, so changes made by Facebook, X or YouTube can break the tool. Run it with `-i` to inspect what the site returns.
