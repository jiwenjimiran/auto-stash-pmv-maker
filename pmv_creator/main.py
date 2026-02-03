"""CLI entry point for PMV Creator."""

import sys
from pathlib import Path
from typing import Optional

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
    required=True,
    help="Tag name to filter markers by (e.g., 'AI_physicalact')",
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
    default=True,
    help="Random selection vs sequential (default: random)",
)
@click.pass_context
def extract_clips(
    ctx: click.Context,
    tag: str,
    count: int,
    duration: Optional[float],
    output: Optional[Path],
    random: bool,
) -> None:
    """Extract video clips from Stash based on marker tags."""
    from .stash import StashClient, ClipExtractor

    config = ctx.obj["config"]

    if not config.validate_stash_api_key():
        click.echo("Error: STASH_API_KEY not configured in .env file", err=True)
        sys.exit(1)

    output_dir = output or config.clips_dir

    click.echo(f"Connecting to Stash at: {config.stash_url}")

    client = StashClient(config.stash_url, config.stash_api_key)

    if not client.test_connection():
        click.echo("Error: Could not connect to Stash. Check URL and API key.", err=True)
        sys.exit(1)

    # Find markers with the specified tag
    click.echo(f"Finding markers with tag: {tag}")
    markers = client.find_all_scene_markers(tag_names=[tag], max_results=count * 2)

    if not markers:
        click.echo(f"No markers found with tag: {tag}", err=True)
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

        if random:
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
# Full Pipeline Command
# =============================================================================


@cli.command("full-pipeline")
@click.option(
    "--audio",
    "-a",
    required=True,
    type=click.Path(exists=True, path_type=Path),
    help="Path to audio file",
)
@click.option(
    "--tag",
    "-t",
    required=True,
    help="Stash marker tag to use for clips",
)
@click.option(
    "--output",
    "-o",
    required=True,
    type=click.Path(path_type=Path),
    help="Output video file path",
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
@click.pass_context
def full_pipeline(
    ctx: click.Context,
    audio: Path,
    tag: str,
    output: Path,
    clip_count: int,
    beats_per_clip: int,
) -> None:
    """Run the full PMV creation pipeline.

    1. Extract clips from Stash by tag
    2. Analyze audio for beats
    3. Generate PMV
    """
    # This invokes the other commands in sequence
    ctx.invoke(
        extract_clips,
        tag=tag,
        count=clip_count,
        duration=None,
        output=None,
        random=True,
    )

    ctx.invoke(
        generate,
        audio=audio,
        clips_dir=None,
        output=output,
        beats_per_clip=beats_per_clip,
        pattern="random",
        preview=False,
    )


def main() -> None:
    """Main entry point."""
    cli(obj={})


if __name__ == "__main__":
    main()
