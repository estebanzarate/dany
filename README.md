# dany.py

Command line tool to download public videos from Facebook and X on Windows and Linux. It only uses the Python standard library.

## Requirements

- Python 3.10 or newer

No additional packages are needed. On Linux, use `python3` instead of `python` if required.

## Supported sites

| Site | Links |
|---|---|
| Facebook | `facebook.com` (share links, reels, videos), `fb.watch` |
| X | `x.com`, `twitter.com` |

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
| `-q hd`, `-q sd` | Choose high or standard quality (default: `hd`) | All |
| `-a` | Download only the audio (M4A) | Facebook |
| `-t` | Also save the cover image (JPG) | All |
| `-s` | Also save the subtitles (SRT), if the video has them | Facebook |
| `-o <folder>` | Output folder, created if it does not exist (default: current folder) | All |
| `-n` | Name the files after the video title or the post text | All |
| `-f <name>` | Use a custom file name, without extension | All |
| `-i` | Show the raw data returned by the site and save it for troubleshooting | All |

`-q` cannot be combined with `-a`, and `-n` cannot be combined with `-f`.

On X, `-a` and `-s` return an error.

## Examples

See what a video offers:

```bash
python dany.py -l "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

Download a Facebook video in standard quality:

```bash
python dany.py -q sd "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

Download an X video with its cover image, in a folder, with a custom name:

```bash
python dany.py -t -o videos -f clip "https://x.com/user/status/1234567890/video/1"
```

Download only the audio of a Facebook video:

```bash
python dany.py -a "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

## File names

By default, files are named `facebook_<video_id>` or `x_<post_id>`. Existing files with the same name are overwritten.

If an X post has several videos, the number at the end of the link (`/video/2`) selects which one to download. Without it, the first one is used.

## How it works

- **Facebook:** reads the video page and looks for the media addresses in its embedded data.
- **X:** queries the public endpoint that X uses to embed posts on other websites, which returns the post text and the MP4 files.

## Limitations

- Videos that require a login are not supported.
- On X, deleted, restricted or age-restricted posts are not available.
- Both methods depend on how each site works internally, so changes made by Facebook or X can break the tool. Run it with `-i` to inspect what the site returns.
