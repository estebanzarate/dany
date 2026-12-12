# fb.py

Command line tool to download public Facebook videos on Windows and Linux. It only uses the Python standard library.

## Requirements

- Python 3.10 or newer

No additional packages are needed. On Linux, use `python3` instead of `python` if required.

## Usage

```bash
python fb.py [options] "<url>"
```

Keep the URL between quotes. Share links, reels and video links are accepted.

## Options

| Option | Description |
|---|---|
| `-h` | Show the help message |
| `-l` | List what is available for a video, with sizes, without downloading |
| `-q hd`, `-q sd` | Choose high or standard quality (default: `hd`) |
| `-a` | Download only the audio (M4A) |
| `-t` | Also save the cover image (JPG) |
| `-s` | Also save the subtitles (SRT), if the video has them |
| `-o <folder>` | Output folder, created if it does not exist (default: current folder) |
| `-n` | Name the files after the video title or description |
| `-f <name>` | Use a custom file name, without extension |
| `-i` | Show the raw page data and save it for troubleshooting |

`-q` cannot be combined with `-a`, and `-n` cannot be combined with `-f`.

If the requested quality is not available, the other one is downloaded.

## Examples

See what a video offers:

```bash
python fb.py -l "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

Download in standard quality:

```bash
python fb.py -q sd "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

Save the video and its cover image in a folder, with a custom name:

```bash
python fb.py -t -o videos -f clip "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

Download only the audio:

```bash
python fb.py -a "https://www.facebook.com/share/r/1ByADAzyDZ/"
```

## File names

By default, files are named `facebook_<video_id>`. Existing files with the same name are overwritten.

## Limitations

- Videos that require a login are not supported.
- The tool reads the Facebook web page, so changes made by Facebook can break it. Run it with `-i` to inspect what the page returns.
