# Auto Stash PMV Maker

Automated PMV (Porn Music Video) creation system that generates beat-synchronized three-panel videos from Stash scene markers.

## Overview

This tool creates PMVs by:
1. Querying your Stash database for scene markers -- by **search query** (performer, studio, title) and/or **marker tag(s)**
2. Extracting video clips from those markers
3. Analyzing an audio track to detect beats (or picking a random track from your `audio_tracks/` folder)
4. Building a timeline that maps clips to beat intervals
5. Rendering the final video with audio

The primary pipeline uses **ClipMash** for rendering. ClipMash must be running.
Videos are imported into ClipMash directly from Stash (by scene ID), so ClipMash
pulls the files itself -- no manual path configuration needed.

A secondary **built-in pipeline** exists (`extract-clips` + `generate` commands) that
extracts clips via FFmpeg and composes a three-panel layout locally, but the `create`
and `full-pipeline` commands always route through ClipMash.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Configure your environment
cp .env.example .env
# Edit .env with your Stash API key

# Simplest: search by performer name, picks random audio automatically
python -m pmv_creator create --search "Mia Malkova"

# Search by studio
python -m pmv_creator create -s "Brazzers" -a mysong.mp3

# Search + tag filter (only blowjob markers from matching performer)
python -m pmv_creator create blowjob --search "Mia Malkova"

# Tags only
python -m pmv_creator create action dance cumshot

# Full control
python -m pmv_creator create action -a song.m4a -o output.mp4 -n 100 -b 8
```

## Installation

### Requirements

- Python 3.9+
- FFmpeg (must be in PATH or configured in .env)
- A running Stash instance with scene markers
- ClipMash (required -- must be running at http://localhost:5174)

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

# ClipMash Configuration (optional)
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
| `--clips` | `-n` | 50 | Number of clips to extract from Stash |
| `--beats` | `-b` | 4 | Number of beats per clip transition |
| `--pattern` | `-p` | random | Clip swap pattern: `random`, `sequential`, `all`, `alternating` |

### Other Commands

#### List Available Tags
```bash
python -m pmv_creator list-tags
python -m pmv_creator list-tags --search "cum"
```

#### Extract Clips Only
```bash
# Single tag
python -m pmv_creator extract-clips -t action -n 50

# Multiple tags
python -m pmv_creator extract-clips -t action -t dance -t cumshot -n 100
```

#### Generate PMV from Existing Clips
```bash
python -m pmv_creator generate \
    --audio song.mp3 \
    --clips-dir ./clips \
    --output pmv.mp4 \
    --beats-per-clip 4 \
    --pattern random
```

#### Analyze Audio
```bash
python -m pmv_creator analyze-audio song.mp3
python -m pmv_creator analyze-audio song.mp3 --beats-per-clip 8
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
# The clipmash_auto.py script can also be run directly
python pmv_creator/clipmash_auto.py --search "Mia Malkova" --audio song.mp3
python pmv_creator/clipmash_auto.py --tag Blowjob_AI --audio song.mp3
python pmv_creator/clipmash_auto.py --search "Brazzers" --tag Blowjob_AI --audio song.mp3 -o my_pmv
```

## Architecture

### Project Structure

```
pmv_creator/
├── __init__.py
├── __main__.py           # Module entry point
├── main.py               # CLI commands (Click framework)
├── config.py             # Configuration management
├── clipmash_auto.py      # ClipMash automation (optional)
├── stash/                # Stash API integration
│   ├── __init__.py
│   ├── client.py         # GraphQL API client
│   ├── queries.py        # GraphQL query definitions
│   └── clip_extractor.py # Extract clips from scenes
├── pmv/                  # PMV generation core
│   ├── __init__.py
│   ├── beat_detector.py  # Audio beat analysis (librosa)
│   ├── timeline.py       # Map beats to clips
│   ├── compositor.py     # Three-panel layout composition
│   └── renderer.py       # Final video output
├── music/                # Audio track management
│   ├── __init__.py
│   ├── youtube_downloader.py  # YouTube downloads
│   └── spotify_importer.py    # Spotify playlist imports
└── utils/
    ├── __init__.py
    └── ffmpeg.py         # FFmpeg command wrappers
```

### Data Flow (create / full-pipeline)

Both `create` and `full-pipeline` always use the ClipMash pipeline.

```
INPUT: Search query and/or marker tag(s) + audio file (or random)
  │
  ▼
STASH QUERY (GraphQL)
  │  --search → findScenes with FindFilterType.q
  │     Searches scene titles, performer names, studio names
  │     Collects scene_markers from matching scenes
  │  --tag   → findSceneMarkers filtered by tag IDs
  │  Both    → search finds scenes, then filter markers by tag
  │
  ▼
IMPORT TO CLIPMASH (type: "stash")
  │  Push Stash credentials to ClipMash
  │  Batch-import scenes by Stash scene ID
  │  ClipMash pulls files directly from Stash
  │  Create markers in ClipMash from Stash markers
  │  Select diverse markers (no back-to-back same video)
  │
  ▼
UPLOAD SONG + BEAT DETECTION (ClipMash)
  │  Upload audio to ClipMash
  │  ClipMash detects beats automatically
  │
  ▼
CLIPMASH RENDER
  │  ClipMash generates clips matched to song duration
  │  Renders final video with audio
  │
  ▼
OUTPUT: Final PMV video file (MP4, 1920x1080)
```

### Data Flow (Built-in Pipeline: extract-clips + generate)

The `extract-clips` and `generate` commands use a local FFmpeg-based pipeline
with a three-panel layout. These are lower-level commands for manual control.

```
INPUT: Marker tags + audio file
  │
  ▼
STASH QUERY (GraphQL findSceneMarkers filtered by tag IDs)
  │
  ▼
CLIP EXTRACTION (FFmpeg)
  │  Extract video segment per marker
  │  Resize/crop to 640x1080 panel size
  │
  ▼
BEAT DETECTION (librosa)
  │  Detect beat positions, estimate BPM
  │  Group beats into intervals (e.g., every 4 beats)
  │
  ▼
TIMELINE BUILDING
  │  Assign clips to 3 panels per beat interval
  │  Swap panels based on pattern (random/sequential/all/alternating)
  │
  ▼
COMPOSITION + RENDER (FFmpeg)
  │  Stack 3 panels horizontally (hstack filter)
  │  Concatenate all segments, add audio
  │
  ▼
OUTPUT: Final PMV video file (MP4, 1920x1080, three-panel layout)
```

## Core Concepts

### Scene Markers

Scene markers are time-stamped tags within video scenes in Stash. They mark specific segments of video content.

**Marker Structure:**
```python
SceneMarker:
    id: str                    # Unique identifier
    title: str                 # Optional description
    seconds: float             # Start time in seconds
    end_seconds: float         # End time in seconds (optional)
    primary_tag: Tag           # Main category tag
    tags: List[Tag]            # Additional tags
    scene: Scene               # Parent scene with file info
```

When you run `create action cumshot`, the system queries Stash for all markers where the `primary_tag` matches either "action" OR "cumshot".

### Search Query

The `--search` flag uses Stash's GraphQL `FindFilterType.q` parameter, which performs
free-text search across multiple indexed fields:

- **Scene titles** - matches against scene title text
- **Performer names** - matches against performer names in scenes
- **Studio names** - matches against studio names
- **Scene codes** - matches against product codes
- **Other indexed fields** - any metadata Stash indexes

When both `--search` and tags are provided, the search finds matching scenes first,
then only markers with a matching `primary_tag` are used. This lets you do things like
"blowjob scenes by Mia Malkova" (`create blowjob --search "Mia Malkova"`).

### Beat Intervals

The beat detector analyzes audio to find beat positions, then groups them into intervals:

```
Audio timeline:
|--beat--|--beat--|--beat--|--beat--|--beat--|--beat--|--beat--|--beat--|
   0.5s     1.0s     1.5s     2.0s     2.5s     3.0s     3.5s     4.0s

With beats_per_clip=4:
|<-------- Interval 1 -------->|<-------- Interval 2 -------->|
         0.5s - 2.5s                    2.5s - 4.5s

Each interval = one clip transition
```

### Swap Patterns

Controls how clips rotate through the three panels:

| Pattern | Behavior |
|---------|----------|
| `random` | Random panel(s) swap each interval |
| `sequential` | Cycle through panels in order (left→center→right) |
| `all` | All three panels swap simultaneously |
| `alternating` | Alternate between swapping outer panels (0,2) and center (1) |

### Three-Panel Layout

The output video is a 1920x1080 composition with three vertical panels:

```
┌──────────────────────────────────────────────────────────┐
│                      1920 x 1080                          │
├──────────────┬──────────────┬──────────────┐             │
│              │              │              │             │
│    Panel 0   │    Panel 1   │    Panel 2   │             │
│   (Left)     │   (Center)   │   (Right)    │   1080px    │
│   640x1080   │   640x1080   │   640x1080   │             │
│              │              │              │             │
│              │              │              │             │
└──────────────┴──────────────┴──────────────┘             │
       640px         640px         640px                    │
└──────────────────────────────────────────────────────────┘
```

Each source clip is scaled/cropped to fit 640x1080, then the three panels are stacked horizontally.

## API Reference

### Stash Client

```python
from pmv_creator.stash import StashClient

client = StashClient(url="http://localhost:9999", api_key="your_key")

# Test connection
client.test_connection()  # Returns True/False

# Find tags
tags = client.find_tags(search="cum", limit=100)

# Find scene markers by tag
markers = client.find_scene_markers(tag_names=["action", "cumshot"], limit=100)

# Find all markers with pagination
all_markers = client.find_all_scene_markers(tag_names=["action"], max_results=500)
```

### Clip Extractor

```python
from pmv_creator.stash import ClipExtractor

extractor = ClipExtractor(
    output_dir=Path("./clips"),
    ffmpeg_path="ffmpeg",
    target_width=640,
    target_height=1080,
    default_duration=4.0,
)

# Extract from a single marker
clip = extractor.extract_from_marker(marker, duration_override=5.0)

# Extract from multiple markers
clips = extractor.extract_from_markers(markers, max_clips=50)

# Extract random selection
clips = extractor.extract_random_clips(markers, count=50)
```

### Beat Detector

```python
from pmv_creator.pmv import BeatDetector

detector = BeatDetector(hop_length=512)

# Detect beats
beat_info = detector.detect_beats(Path("song.mp3"))
print(f"Tempo: {beat_info.tempo} BPM")
print(f"Beats: {beat_info.beat_count}")
print(f"Duration: {beat_info.duration}s")

# Get beat intervals
intervals = detector.get_beat_intervals(beat_info, beats_per_interval=4)
```

### Timeline Builder

```python
from pmv_creator.pmv import TimelineBuilder
from pmv_creator.pmv.timeline import SwapPattern

builder = TimelineBuilder(
    clips=[Path("clip1.mp4"), Path("clip2.mp4"), ...],
    swap_pattern=SwapPattern.RANDOM,
    panels_to_swap=1,
)

# Build from beat intervals
timeline = builder.build_timeline(intervals, audio_path=Path("song.mp3"))

# Or build directly from audio
timeline = builder.build_from_audio(Path("song.mp3"), beats_per_clip=4)
```

### PMV Renderer

```python
from pmv_creator.pmv import PMVRenderer

renderer = PMVRenderer(
    ffmpeg_path="ffmpeg",
    temp_dir=Path("./temp"),
    keep_temp_files=False,
)

# Render full PMV
output = renderer.render(
    timeline,
    output_path=Path("output.mp4"),
    progress_callback=lambda p: print(f"{p.phase}: {p.percent:.1f}%"),
)

# Render preview (first 10 segments)
preview = renderer.render_preview(timeline, Path("preview.mp4"), max_segments=10)
```

### ClipMash Automation

```python
from pmv_creator.clipmash_auto import ClipMashAuto

auto = ClipMashAuto(
    clipmash_url="http://localhost:5174",
    stash_url="http://localhost:9999",
    stash_api_key="your_key",
)

# Search for markers by performer/studio/title
markers = auto.get_markers_by_search("Mia Malkova", limit=100)

# Get markers by tag (original method)
markers = auto.get_markers_by_tag("Blowjob_AI", limit=100)

# Full compilation with search
result = auto.create_compilation(
    search_query="Mia Malkova",
    audio_path="song.mp3",
    output_name="mia_pmv",
    clip_count=50,
)

# Full compilation with search + tag filter
result = auto.create_compilation(
    search_query="Mia Malkova",
    marker_tags=["Blowjob_AI"],
    audio_path="song.mp3",
    output_name="mia_bj_pmv",
    clip_count=50,
)

# Multiple tags (OR'd together)
result = auto.create_compilation(
    marker_tags=["Blowjob_AI", "Cumshot"],
    audio_path="song.mp3",
    output_name="multi_tag_pmv",
    clip_count=50,
)
```

## Troubleshooting

### Common Issues

**"No markers found with tags"**
- Check that your tag names match exactly (case-insensitive)
- Use `list-tags` to see available tags and their marker counts
- Ensure markers exist in Stash with those tags

**"Could not connect to Stash"**
- Verify STASH_URL in .env is correct
- Check that Stash is running
- Verify API key is valid

**"ClipMash is not running"**
- ClipMash must be running for all `create` and `full-pipeline` commands
- Start it before running the command
- Default URL: `http://localhost:5174`

**"ClipMash import failed" or "Imported 0 videos"**
- The tool pushes Stash credentials to ClipMash automatically, but ensure
  your `STASH_API_KEY` in `.env` is valid
- ClipMash imports videos from Stash by scene ID (`type: "stash"`)
- If Stash import fails, the tool falls back to importing by directory path

**"No audio files found"**
- Add audio files (.mp3, .m4a, .wav, .flac, .ogg) to `audio_tracks/` folder
- Or specify audio with `--audio` option

**FFmpeg errors**
- Ensure FFmpeg is installed and in PATH
- Or set FFMPEG_PATH in .env to full path

**Beat detection fails**
- Install librosa: `pip install librosa`
- Ensure audio file is not corrupted

### Performance Tips

- Extract more clips than needed (`-n 100`) for better variety
- Use `--beats 8` for slower transitions
- Use SSD for clips/temp directories
- Close other applications during rendering

## License

MIT License
