"""CLI entry point for PMV Creator."""

import random
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import click
from tqdm import tqdm

from .config import Config, get_config


@click.group()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True, path_type=Path),
    help="Path to .env config file",
)
@click.pass_context
def cli(ctx: click.Context, config: Optional[Path]) -> None:
    """PMV Creator - Automatic PMV generation with Stash integration."""
    ctx.ensure_object(dict)

    # Load configuration
    if config:
        ctx.obj["config"] = Config.load(config)
    else:
        ctx.obj["config"] = get_config()

    ctx.obj["config"].ensure_directories()


# =============================================================================
# Music Download Commands
# =============================================================================


@cli.command("download-youtube")
@click.argument("url")
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path),
    help="Output directory (default: from config)",
)
@click.pass_context
def download_youtube(ctx: click.Context, url: str, output: Optional[Path]) -> None:
    """Download audio from a YouTube playlist or video."""
    from .music import YouTubeDownloader

    config = ctx.obj["config"]
    output_dir = output or config.audio_output_dir

    click.echo(f"Downloading from YouTube to: {output_dir}")

    downloader = YouTubeDownloader(output_dir)

    # Get playlist info first
    info = downloader.get_playlist_info(url)
    if info:
        click.echo(f"Playlist: {info.title}")
        click.echo(f"Tracks: {info.track_count}")

        with tqdm(total=info.track_count, desc="Downloading") as pbar:
            def progress(title: str, current: int, total: int) -> None:
                pbar.set_description(f"Downloading: {title[:40]}")
                pbar.update(1)

            results = downloader.download_playlist(url, progress_callback=progress)
    else:
        # Single video
        click.echo("Downloading single video...")
        result = downloader.download_single(url)
        results = [result]

    # Summary
    success = sum(1 for r in results if r.success)
    click.echo(f"\nDownloaded: {success}/{len(results)} tracks")


@cli.command("download-spotify")
@click.argument("csv_path", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path),
    help="Output directory (default: from config)",
)
@click.option(
    "--name",
    "-n",
    help="Playlist name for output folder (default: CSV filename)",
)
@click.pass_context
def download_spotify(
    ctx: click.Context,
    csv_path: Path,
    output: Optional[Path],
    name: Optional[str],
) -> None:
    """Download tracks from a Spotify Exportify CSV file."""
    from .music import SpotifyImporter

    config = ctx.obj["config"]
    output_dir = output or config.audio_output_dir

    click.echo(f"Importing from Exportify CSV: {csv_path}")
    click.echo(f"Output directory: {output_dir}")

    importer = SpotifyImporter(output_dir)

    # Parse CSV to get track count
    tracks = importer.parse_csv(csv_path)
    click.echo(f"Found {len(tracks)} tracks")

    with tqdm(total=len(tracks), desc="Downloading") as pbar:
        def progress(title: str, current: int, total: int) -> None:
            pbar.set_description(f"{title[:40]}")
            pbar.update(1)

        results = importer.download_from_csv(
            csv_path,
            playlist_name=name,
            progress_callback=progress,
        )

    # Summary
    success = sum(1 for r in results if r.success)
    click.echo(f"\nDownloaded: {success}/{len(results)} tracks")


# =============================================================================
# Stash Commands
# =============================================================================


@cli.command("extract-clips")
@click.option(
    "--tag",
    "-t",
    "tags",
    multiple=True,
    required=True,
    help="Tag name(s) to filter markers by. Can be specified multiple times (e.g., -t 'action' -t 'dance')",
)
@click.option(
    "--count",
    "-n",
    default=50,
    type=int,
    help="Number of clips to extract (default: 50)",
)
@click.option(
    "--duration",
    "-d",
    type=float,
    help="Override clip duration in seconds",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path),
    help="Output directory (default: from config)",
)
@click.option(
    "--random/--sequential",
    "use_random",
    default=True,
    help="Random selection vs sequential (default: random)",
)
@click.pass_context
def extract_clips(
    ctx: click.Context,
    tags: tuple,
    count: int,
    duration: Optional[float],
    output: Optional[Path],
    use_random: bool,
) -> None:
    """Extract video clips from Stash based on marker tags.

    Supports multiple tags - clips matching ANY of the specified tags will be included.
    """
    from .stash import StashClient, ClipExtractor

    config = ctx.obj["config"]

    if not config.validate_stash_api_key():
        click.echo("Error: STASH_API_KEY not configured in .env file", err=True)
        sys.exit(1)

    output_dir = output or config.clips_dir
    tag_list = list(tags)

    click.echo(f"Connecting to Stash at: {config.stash_url}")

    client = StashClient(config.stash_url, config.stash_api_key)

    if not client.test_connection():
        click.echo("Error: Could not connect to Stash. Check URL and API key.", err=True)
        sys.exit(1)

    # Find markers with the specified tags
    click.echo(f"Finding markers with tags: {', '.join(tag_list)}")
    markers = client.find_all_scene_markers(tag_names=tag_list, max_results=count * 2)

    if not markers:
        click.echo(f"No markers found with tags: {', '.join(tag_list)}", err=True)
        sys.exit(1)

    click.echo(f"Found {len(markers)} markers")

    # Extract clips
    extractor = ClipExtractor(
        output_dir=output_dir,
        ffmpeg_path=config.ffmpeg_path,
        default_duration=duration or config.default_clip_duration,
    )

    with tqdm(total=min(count, len(markers)), desc="Extracting clips") as pbar:
        def progress(title: str, current: int, total: int) -> None:
            pbar.set_description(f"Extracting: {title[:30]}")
            pbar.update(1)

        if use_random:
            clips = extractor.extract_random_clips(
                markers,
                count=count,
                duration_override=duration,
                progress_callback=progress,
            )
        else:
            clips = extractor.extract_from_markers(
                markers[:count],
                duration_override=duration,
                progress_callback=progress,
            )

    click.echo(f"\nExtracted {len(clips)} clips to: {output_dir}")


@cli.command("list-tags")
@click.option("--search", "-s", help="Search term to filter tags")
@click.pass_context
def list_tags(ctx: click.Context, search: Optional[str]) -> None:
    """List available tags from Stash."""
    from .stash import StashClient

    config = ctx.obj["config"]

    if not config.validate_stash_api_key():
        click.echo("Error: STASH_API_KEY not configured in .env file", err=True)
        sys.exit(1)

    client = StashClient(config.stash_url, config.stash_api_key)

    if not client.test_connection():
        click.echo("Error: Could not connect to Stash.", err=True)
        sys.exit(1)

    tags = client.find_tags(search=search, limit=100)

    # Sort by marker count
    tags.sort(key=lambda t: t.scene_marker_count, reverse=True)

    click.echo(f"\n{'Tag Name':<40} {'Markers':>10}")
    click.echo("-" * 52)

    for tag in tags:
        if tag.scene_marker_count > 0:
            click.echo(f"{tag.name:<40} {tag.scene_marker_count:>10}")


# =============================================================================
# PMV Generation Commands
# =============================================================================


@cli.command("generate")
@click.option(
    "--audio",
    "-a",
    required=True,
    type=click.Path(exists=True, path_type=Path),
    help="Path to audio file (M4A, MP3, etc.)",
)
@click.option(
    "--clips-dir",
    "-c",
    type=click.Path(exists=True, path_type=Path),
    help="Directory containing video clips (default: from config)",
)
@click.option(
    "--output",
    "-o",
    required=True,
    type=click.Path(path_type=Path),
    help="Output video file path",
)
@click.option(
    "--beats-per-clip",
    "-b",
    default=4,
    type=int,
    help="Number of beats per clip transition (default: 4)",
)
@click.option(
    "--pattern",
    "-p",
    type=click.Choice(["random", "sequential", "all", "alternating"]),
    default="random",
    help="Clip swap pattern (default: random)",
)
@click.option(
    "--preview",
    is_flag=True,
    help="Generate a short preview instead of full video",
)
@click.pass_context
def generate(
    ctx: click.Context,
    audio: Path,
    clips_dir: Optional[Path],
    output: Path,
    beats_per_clip: int,
    pattern: str,
    preview: bool,
) -> None:
    """Generate a PMV from audio and video clips."""
    from .pmv import BeatDetector, TimelineBuilder, PMVRenderer
    from .pmv.timeline import SwapPattern
    from .pmv.renderer import RenderProgress

    config = ctx.obj["config"]
    clips_dir = clips_dir or config.clips_dir

    # Find all clips in directory
    clip_extensions = {".mp4", ".mkv", ".avi", ".mov", ".webm"}
    clips = [
        f for f in clips_dir.iterdir()
        if f.is_file() and f.suffix.lower() in clip_extensions
    ]

    if len(clips) < 3:
        click.echo(f"Error: Need at least 3 clips in {clips_dir}", err=True)
        sys.exit(1)

    click.echo(f"Found {len(clips)} clips")
    click.echo(f"Audio: {audio}")

    # Detect beats
    click.echo("\nAnalyzing audio for beats...")
    detector = BeatDetector()
    beat_info = detector.detect_beats(audio)
    click.echo(f"Tempo: {beat_info.tempo:.1f} BPM")
    click.echo(f"Beats detected: {beat_info.beat_count}")
    click.echo(f"Duration: {beat_info.duration:.1f}s")

    # Build timeline
    click.echo("\nBuilding timeline...")
    swap_pattern = SwapPattern(pattern)
    builder = TimelineBuilder(clips, swap_pattern=swap_pattern)
    intervals = detector.get_beat_intervals(beat_info, beats_per_clip)
    timeline = builder.build_timeline(intervals, audio)
    click.echo(f"Timeline segments: {timeline.segment_count}")

    # Render
    click.echo("\nRendering PMV...")
    renderer = PMVRenderer(ffmpeg_path=config.ffmpeg_path)

    with tqdm(total=timeline.segment_count, desc="Rendering") as pbar:
        def progress(p: RenderProgress) -> None:
            pbar.set_description(f"{p.phase}")
            pbar.n = p.current_segment
            pbar.refresh()

        if preview:
            output_path = renderer.render_preview(
                timeline,
                output,
                max_segments=10,
                progress_callback=progress,
            )
        else:
            output_path = renderer.render(
                timeline,
                output,
                progress_callback=progress,
            )

    click.echo(f"\nPMV saved to: {output_path}")


@cli.command("analyze-audio")
@click.argument("audio_path", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--beats-per-clip",
    "-b",
    default=4,
    type=int,
    help="Number of beats per clip (for interval calculation)",
)
def analyze_audio(audio_path: Path, beats_per_clip: int) -> None:
    """Analyze an audio file and display beat information."""
    from .pmv import BeatDetector

    click.echo(f"Analyzing: {audio_path}")

    detector = BeatDetector()
    beat_info = detector.detect_beats(audio_path)

    click.echo(f"\nTempo: {beat_info.tempo:.1f} BPM")
    click.echo(f"Duration: {beat_info.duration:.1f} seconds")
    click.echo(f"Total beats: {beat_info.beat_count}")
    click.echo(f"Average beat interval: {beat_info.average_beat_interval:.3f}s")

    intervals = detector.get_beat_intervals(beat_info, beats_per_clip)
    click.echo(f"\nWith {beats_per_clip} beats per clip:")
    click.echo(f"  Total segments: {len(intervals)}")
    if intervals:
        avg_duration = sum(i.duration for i in intervals) / len(intervals)
        click.echo(f"  Average segment duration: {avg_duration:.2f}s")

    # Show first few beat times
    click.echo(f"\nFirst 10 beat times:")
    for i, t in enumerate(beat_info.timestamps[:10]):
        click.echo(f"  Beat {i + 1}: {t:.3f}s")


# =============================================================================
# Audio Selection Helpers
# =============================================================================


def get_audio_files_from_directory(directory: Path) -> List[Path]:
    """Recursively find all audio files in a directory."""
    audio_extensions = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".aac", ".wma"}
    audio_files = []

    if not directory.exists():
        return []

    for path in directory.rglob("*"):
        if path.is_file() and path.suffix.lower() in audio_extensions:
            audio_files.append(path)

    return audio_files


def select_random_audio(config: Config) -> Optional[Path]:
    """Select a random audio file from the audio_tracks directory."""
    audio_files = get_audio_files_from_directory(config.audio_tracks_dir)

    if not audio_files:
        return None

    return random.choice(audio_files)


# =============================================================================
# Full Pipeline Command
# =============================================================================


@cli.command("full-pipeline")
@click.option(
    "--audio",
    "-a",
    type=click.Path(exists=True, path_type=Path),
    help="Path to audio file. If not provided, selects random audio from audio_tracks directory.",
)
@click.option(
    "--tag",
    "-t",
    "tags",
    multiple=True,
    help="Stash marker tag(s) to use for clips. Can be specified multiple times.",
)
@click.option(
    "--search",
    "-s",
    help="Free-text search query (less precise, searches all fields).",
)
@click.option(
    "--performer",
    "-p",
    help="Filter by performer name (exact match, more precise than --search).",
)
@click.option(
    "--studio",
    help="Filter by studio name (exact match, more precise than --search).",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path),
    help="Output video file path. If not provided, auto-generates based on tags/search and timestamp.",
)
@click.option(
    "--clip-count",
    "-n",
    default=50,
    type=int,
    help="Number of clips to extract (default: 50)",
)
@click.option(
    "--beats-per-clip",
    "-b",
    default=4,
    type=int,
    help="Beats per clip transition (default: 4)",
)
@click.option(
    "--pattern",
    "-p",
    type=click.Choice(["random", "sequential", "all", "alternating"]),
    default="random",
    help="Clip swap pattern (default: random)",
)
@click.pass_context
def full_pipeline(
    ctx: click.Context,
    audio: Optional[Path],
    tags: tuple,
    search: Optional[str],
    performer: Optional[str],
    studio: Optional[str],
    output: Optional[Path],
    clip_count: int,
    beats_per_clip: int,
    pattern: str,
) -> None:
    """Run the full PMV creation pipeline.

    Requires at least one of --tag, --search, --performer, or --studio.

    1. Extract clips from Stash by tag(s), performer, studio, and/or search query
    2. Analyze audio for beats
    3. Generate PMV

    Examples:

        # Filter by performer name (most precise)
        pmv-creator full-pipeline --performer "Mia Malkova"

        # Filter by studio
        pmv-creator full-pipeline --studio "Brazzers" -a music.mp3

        # Performer + tag filter
        pmv-creator full-pipeline --performer "Mia Malkova" -t blowjob

        # Tags only
        pmv-creator full-pipeline -t action -t dance -a music.mp3 -o output.mp4

        # Free-text search (less precise)
        pmv-creator full-pipeline --search "some keywords"
    """
    config = ctx.obj["config"]
    tag_list = list(tags)

    if not tag_list and not search and not performer and not studio:
        click.echo("Error: At least one of --tag, --search, --performer, or --studio is required.", err=True)
        sys.exit(1)

    # Select audio file
    if audio is None:
        click.echo("No audio specified, selecting random audio from audio_tracks...")
        audio = select_random_audio(config)
        if audio is None:
            click.echo(
                f"Error: No audio files found in {config.audio_tracks_dir}. "
                "Either provide --audio or add audio files to the audio_tracks directory.",
                err=True,
            )
            sys.exit(1)
        click.echo(f"Selected audio: {audio.name}")

    # Generate output path if not provided
    if output is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if performer:
            name_str = performer.replace(" ", "_")[:20]
        elif studio:
            name_str = studio.replace(" ", "_")[:20]
        elif search:
            name_str = search.replace(" ", "_")[:20]
        else:
            name_str = "_".join(t[:10] for t in tag_list[:3])
        output = config.output_dir / f"pmv_{name_str}_{timestamp}.mp4"
        click.echo(f"Output will be saved to: {output}")

    # Use ClipMash pipeline for all compilation workflows
    from .clipmash_auto import ClipMashAuto

    auto = ClipMashAuto(
        clipmash_url=getattr(config, "clipmash_url", "http://localhost:5174"),
        stash_url=config.stash_url,
        stash_api_key=config.stash_api_key,
    )

    if not auto.check_health():
        click.echo("Error: ClipMash is not running. Start it first.", err=True)
        sys.exit(1)

    result = auto.create_compilation(
        marker_tags=tag_list or None,
        audio_path=str(audio),
        output_name=output.name,
        clip_count=clip_count,
        search_query=search,
        performer=performer,
        studio=studio,
    )

    if result:
        click.echo(f"\nPMV saved to: {result}")
    else:
        click.echo("Failed to create PMV.", err=True)
        sys.exit(1)


# =============================================================================
# Simple Create Command (Main Entry Point)
# =============================================================================


@cli.command("create")
@click.argument("tags", nargs=-1)
@click.option(
    "--performer",
    "-p",
    help="Filter by performer name (exact match, most precise).",
)
@click.option(
    "--studio",
    help="Filter by studio name (exact match).",
)
@click.option(
    "--search",
    "-s",
    help="Free-text search query (less precise, searches all fields).",
)
@click.option(
    "--audio",
    "-a",
    type=click.Path(exists=True, path_type=Path),
    help="Path to audio file. If not provided, selects random audio from audio_tracks directory.",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path),
    help="Output video file path. If not provided, auto-generates based on tags/search.",
)
@click.option(
    "--clips",
    "-n",
    default=50,
    type=int,
    help="Number of clips to extract (default: 50)",
)
@click.option(
    "--beats",
    "-b",
    default=4,
    type=int,
    help="Beats per clip transition (default: 4)",
)
@click.option(
    "--pattern",
    type=click.Choice(["random", "sequential", "all", "alternating"]),
    default="random",
    help="Clip swap pattern (default: random)",
)
@click.pass_context
def create(
    ctx: click.Context,
    tags: tuple,
    performer: Optional[str],
    studio: Optional[str],
    search: Optional[str],
    audio: Optional[Path],
    output: Optional[Path],
    clips: int,
    beats: int,
    pattern: str,
) -> None:
    """Create a PMV from Stash marker tags, performer, studio, or search query.

    This is the main command. Provide marker tags as positional arguments,
    a --performer, --studio, and/or --search. The system will:

    1. Query Stash for clips matching those filters
    2. Select an audio track (provided or random from audio_tracks folder)
    3. Detect beats in the audio
    4. Generate a PMV synchronized to the beat

    Examples:

        # Filter by performer (most precise)
        pmv-creator create --performer "Mia Malkova"

        # Filter by studio
        pmv-creator create --studio "Brazzers" -a mysong.mp3

        # Tags only
        pmv-creator create action dance cumshot

        # Performer + tag filter
        pmv-creator create blowjob --performer "Mia Malkova"

        # Full control
        pmv-creator create anal --studio "Brazzers" -a song.m4a -o myvideo.mp4 -n 100
    """
    if not tags and not search and not performer and not studio:
        click.echo("Error: Provide at least one tag, --performer, --studio, or --search.", err=True)
        sys.exit(1)

    # Delegate to full-pipeline
    ctx.invoke(
        full_pipeline,
        audio=audio,
        tags=tags,
        search=search,
        performer=performer,
        studio=studio,
        output=output,
        clip_count=clips,
        beats_per_clip=beats,
        pattern=pattern,
    )


def main() -> None:
    """Main entry point."""
    cli(obj={})


if __name__ == "__main__":
    main()
