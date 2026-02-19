# Auto Stash PMV Maker

Automated PMV (Porn Music Video) creation system that generates beat-synchronized compilation videos from Stash scene markers using ClipMash.

## Overview

This tool creates PMVs by:
1. Querying your Stash database for scene markers -- by **performer**, **studio**, **search query**, and/or **marker tag(s)**
2. Importing those scenes into ClipMash
3. Uploading an audio track (or picking a random one from your `audio_tracks/` folder)
4. Having ClipMash render a compilation with clips matched to the song duration
5. Copying the finished video to your output directory

**ClipMash** handles the rendering. It must be running for all video creation commands.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Configure your environment
cp .env.example .env
# Edit .env with your Stash API key

# Search by performer name (picks random audio automatically)
python -m pmv_creator create --search "Mia Malkova"

# Search by studio
python -m pmv_creator create -s "Brazzers" -a mysong.mp3

# Filter by performer + tag
python -m pmv_creator create blowjob --search "Mia Malkova"

# Tags only
python -m pmv_creator create action dance cumshot

# Full control
python -m pmv_creator create action -a song.m4a -o output.mp4 -n 100
```

## Web UI

A web interface is also available for queue-based PMV creation:

```bash
python -m pmv_creator.web
# Open http://localhost:5889
```

The web UI supports:
- Filtering by performer, studio, search query, or tags
- Audio track selection from your `audio_tracks/` directory (or random)
- Job queue with progress tracking and logs
- Persistent settings (Stash URL, API key, directories)

### Docker

```bash
docker-compose up -d
```

This starts both the web UI and ClipMash containers.

## Installation

### Requirements

- Python 3.9+
- FFmpeg (must be in PATH or configured in .env)
- A running Stash instance with scene markers
- ClipMash (must be running at http://localhost:5174)

### Setup

1. Clone the repository:
```bash
git clone <repo-url>
cd auto-stash-pmv-maker
```

2. Install Python dependencies:
```bash
pip install -r requirements.txt
```

3. Create and configure `.env`:
```bash
cp .env.example .env
```

4. Edit `.env` with your settings (see Configuration section)

5. Add audio files to `audio_tracks/` folder (or configure `AUDIO_TRACKS_DIR`)

## Configuration

Configuration is loaded from a `.env` file. Copy `.env.example` to `.env` and edit:

```ini
# Stash Configuration (REQUIRED)
STASH_URL=http://localhost:9999
STASH_API_KEY=your_api_key_here

# Paths
AUDIO_OUTPUT_DIR=./audio_downloads    # Where downloaded music is saved
AUDIO_TRACKS_DIR=./audio_tracks       # Where to look for random audio selection
CLIPS_DIR=./clips                     # Where extracted clips are stored
OUTPUT_DIR=./output                   # Where final PMVs are saved

# FFmpeg (optional - uses system PATH if not specified)
FFMPEG_PATH=ffmpeg

# PMV Settings
DEFAULT_CLIP_DURATION=4.0    # Default clip length in seconds
BEATS_PER_CLIP=4             # Number of beats per clip transition
VIDEO_WIDTH=1920             # Output video width
VIDEO_HEIGHT=1080            # Output video height

# ClipMash Configuration
CLIPMASH_URL=http://localhost:5174
```

### Getting Your Stash API Key

1. Open Stash in your browser
2. Go to Settings > Security
3. Generate an API key
4. Copy the key to your `.env` file

## Usage

### Main Command: `create`

The simplest way to create a PMV. Accepts a **search query**, **marker tags**, or both.

```bash
# Search by performer name (random audio, auto output filename)
python -m pmv_creator create --search "Mia Malkova"

# Search by studio
python -m pmv_creator create -s "Brazzers"

# Search + tag filter (blowjob markers from scenes matching the performer)
python -m pmv_creator create blowjob --search "Mia Malkova"

# Tags only
python -m pmv_creator create action dance cumshot

# With specific audio file
python -m pmv_creator create -s "Brazzers" -a /path/to/song.mp3

# Full control
python -m pmv_creator create blowjob anal \
    --search "Mia Malkova" \
    -a song.m4a \
    -o output.mp4 \
    -n 100
```

**How search works:** The `--search` / `-s` flag passes a free-text query to Stash's
`FindFilterType.q` field, which searches across scene titles, performer names, studio
names, and other indexed fields. All scene markers from matching scenes are collected
and fed into the ClipMash rendering pipeline. If tags are also provided, markers are
filtered to only those matching the tag.

#### Options

| Option | Short | Default | Description |
|--------|-------|---------|-------------|
| `TAGS` | | | Positional args. Marker tag names to filter by. Optional if `--search` is provided |
| `--search` | `-s` | | Free-text search query (performer, studio, scene title, etc.) |
| `--audio` | `-a` | Random | Path to audio file. If not provided, selects randomly from `audio_tracks/` |
| `--output` | `-o` | Auto | Output file path. Auto-generates from tags/search and timestamp if not provided |
| `--clips` | `-n` | 50 | Number of clips to use |
| `--beats` | `-b` | 4 | Number of beats per clip transition |

### Other Commands

#### List Available Tags
```bash
python -m pmv_creator list-tags
python -m pmv_creator list-tags --search "cum"
```

#### Full Pipeline (Alternative to `create`)
```bash
# With search
python -m pmv_creator full-pipeline --search "Mia Malkova" -a song.mp3

# With tags
python -m pmv_creator full-pipeline -t action -t dance -a song.mp3 -o output.mp4

# Search + tag filter
python -m pmv_creator full-pipeline --search "Brazzers" -t blowjob -a song.mp3
```

#### Direct ClipMash Script
```bash
python pmv_creator/clipmash_auto.py --search "Mia Malkova" --audio song.mp3
python pmv_creator/clipmash_auto.py --tag Blowjob_AI --audio song.mp3
python pmv_creator/clipmash_auto.py --performer "Mia Malkova" --audio song.mp3
python pmv_creator/clipmash_auto.py --studio "Brazzers" --tag Blowjob_AI --audio song.mp3 -o my_pmv
```

#### Download Music

From YouTube:
```bash
python -m pmv_creator download-youtube "https://youtube.com/watch?v=..."
python -m pmv_creator download-youtube "https://youtube.com/playlist?list=..."
```

From Spotify (via Exportify CSV):
```bash
python -m pmv_creator download-spotify playlist.csv
```

#### Analyze Audio
```bash
python -m pmv_creator analyze-audio song.mp3
python -m pmv_creator analyze-audio song.mp3 --beats-per-clip 8
```

## Architecture

### How It Works

```
INPUT: Performer/studio/search/tags + audio file (or random)
  |
  v
STASH QUERY (GraphQL)
  |  --performer / --studio -> findScenes filtered by performer/studio ID
  |  --search -> findScenes with free-text query
  |  --tag    -> findSceneMarkers filtered by tag ID
  |  Combined -> search finds scenes, then filter markers by tag
  |
  v
IMPORT TO CLIPMASH
  |  Push Stash credentials to ClipMash
  |  Import scenes by Stash scene ID (ClipMash pulls files from Stash)
  |  Fall back to local file import for .mp4 files if Stash import fails
  |  Create markers in ClipMash from Stash markers
  |  Select diverse markers (no back-to-back clips from the same video)
  |
  v
UPLOAD SONG + BEAT DETECTION
  |  Upload audio to ClipMash
  |  ClipMash detects beats automatically
  |
  v
CLIPMASH RENDER
  |  Generate clips matched to song duration
  |  Render final video with audio overlay
  |
  v
OUTPUT: PMV video file (MP4, 1920x1080)
```

### Project Structure

```
pmv_creator/
├── __init__.py
├── __main__.py           # Module entry point
├── main.py               # CLI commands (Click framework)
├── config.py             # Configuration management (.env loading)
├── clipmash_auto.py      # ClipMash automation (main rendering pipeline)
├── web.py                # Web UI with job queue
├── stash/                # Stash API integration
│   ├── client.py         # GraphQL API client
│   ├── queries.py        # GraphQL query definitions
│   └── clip_extractor.py # Extract clips from scenes via FFmpeg
├── pmv/                  # Local PMV generation (alternative pipeline)
│   ├── beat_detector.py  # Audio beat analysis (librosa)
│   ├── timeline.py       # Map beats to clips
│   ├── compositor.py     # Video layout composition
│   └── renderer.py       # Final video rendering
├── music/                # Audio track management
│   ├── youtube_downloader.py  # YouTube downloads
│   └── spotify_importer.py    # Spotify playlist imports
└── utils/
    └── ffmpeg.py         # FFmpeg command wrappers
```

## Core Concepts

### Scene Markers

Scene markers are time-stamped tags within video scenes in Stash. They mark specific segments of video content (e.g., a 30-second blowjob segment starting at 5:20).

When you run `create action cumshot`, the system queries Stash for all markers where the `primary_tag` matches either "action" OR "cumshot".

### Search vs Performer/Studio vs Tags

| Method | Flag | Precision | How it works |
|--------|------|-----------|-------------|
| Performer | `--performer` | Exact | Looks up performer ID, filters scenes by that ID |
| Studio | `--studio` | Exact | Looks up studio ID, filters scenes by that ID |
| Search | `--search` | Broad | Free-text search across titles, performers, studios |
| Tags | positional | Exact | Filters markers by primary tag name |

These can be combined: `create blowjob --performer "Mia Malkova"` finds blowjob-tagged markers from Mia Malkova's scenes.

### Clip Diversity

The tool ensures variety in the output by:
- Requesting 5x more markers than needed to account for import failures
- Shuffling markers randomly
- Selecting clips so no two consecutive clips come from the same video
- Distributing clips across as many different source videos as possible

## Troubleshooting

### Common Issues

**"No markers found"**
- Check that your tag names match (case-insensitive)
- Use `list-tags` to see available tags and their counts
- Ensure markers exist in Stash with those tags

**"Could not connect to Stash"**
- Verify `STASH_URL` in `.env` is correct
- Check that Stash is running
- Verify API key is valid

**"ClipMash is not running"**
- ClipMash must be running for all video creation commands
- Default URL: http://localhost:5174

**"Imported 0 videos"**
- The tool pushes Stash credentials to ClipMash automatically
- Ensure your `STASH_API_KEY` in `.env` is valid
- If Stash import fails, the tool falls back to local file path import

**"No audio files found"**
- Add audio files (.mp3, .m4a, .wav, .flac, .ogg) to `audio_tracks/`
- Or specify audio with `--audio`

## License

MIT License
