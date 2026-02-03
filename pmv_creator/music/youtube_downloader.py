"""YouTube playlist downloader using yt-dlp."""

import subprocess
import sys
import json
import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional, Callable
from enum import Enum


def _get_ytdlp_command() -> List[str]:
    """Get the command to run yt-dlp (handles Windows PATH issues)."""
    # Try running as module first (more reliable on Windows)
    return [sys.executable, "-m", "yt_dlp"]


class DownloadStatus(Enum):
    """Status of a download operation."""

    SUCCESS = "success"
    SKIPPED = "skipped"  # Already downloaded
    FAILED = "failed"
    UNAVAILABLE = "unavailable"  # Video not available


@dataclass
class DownloadResult:
    """Result of a single download operation."""

    title: str
    artist: Optional[str]
    filepath: Optional[Path]
    status: DownloadStatus
    error: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.status in (DownloadStatus.SUCCESS, DownloadStatus.SKIPPED)


@dataclass
class PlaylistInfo:
    """Information about a playlist."""

    title: str
    url: str
    track_count: int
    tracks: List[dict] = field(default_factory=list)


class YouTubeDownloader:
    """Download audio from YouTube playlists and videos using yt-dlp."""

    def __init__(
        self,
        output_dir: Path,
        audio_format: str = "m4a",
        audio_quality: str = "0",  # Best quality
    ):
        """
        Initialize the downloader.

        Args:
            output_dir: Directory to save downloaded files.
            audio_format: Output audio format (m4a, mp3, opus, etc.).
            audio_quality: Audio quality (0 = best, 9 = worst for variable bitrate).
        """
        self.output_dir = Path(output_dir)
        self.audio_format = audio_format
        self.audio_quality = audio_quality
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @property
    def archive_path(self) -> Path:
        """Path to the download archive file."""
        return self.output_dir / ".download_archive"

    def get_playlist_info(self, url: str) -> Optional[PlaylistInfo]:
        """
        Get information about a playlist without downloading.

        Args:
            url: YouTube playlist URL.

        Returns:
            PlaylistInfo object or None if not a valid playlist.
        """
        command = _get_ytdlp_command() + [
            "--flat-playlist",
            "--dump-json",
            url,
        ]

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
            )

            if result.returncode != 0:
                return None

            tracks = []
            playlist_title = "Unknown Playlist"

            for line in result.stdout.strip().split("\n"):
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    tracks.append(data)
                    # Get playlist title from first entry
                    if "playlist_title" in data:
                        playlist_title = data["playlist_title"]
                except json.JSONDecodeError:
                    continue

            return PlaylistInfo(
                title=playlist_title,
                url=url,
                track_count=len(tracks),
                tracks=tracks,
            )

        except FileNotFoundError:
            raise RuntimeError("yt-dlp not found. Please install it: pip install yt-dlp")

    def download_playlist(
        self,
        url: str,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> List[DownloadResult]:
        """
        Download all tracks from a YouTube playlist.

        Args:
            url: YouTube playlist URL.
            progress_callback: Optional callback(title, current, total) for progress updates.

        Returns:
            List of DownloadResult objects.
        """
        # Get playlist info first
        info = self.get_playlist_info(url)
        if not info:
            return [
                DownloadResult(
                    title="Unknown",
                    artist=None,
                    filepath=None,
                    status=DownloadStatus.FAILED,
                    error="Could not retrieve playlist information",
                )
            ]

        # Create subdirectory for playlist
        playlist_dir = self.output_dir / self._sanitize_filename(info.title)
        playlist_dir.mkdir(parents=True, exist_ok=True)

        # Output template
        output_template = str(playlist_dir / "%(title)s.%(ext)s")

        command = _get_ytdlp_command() + [
            "-x",  # Extract audio
            "--audio-format",
            self.audio_format,
            "--audio-quality",
            self.audio_quality,
            "-o",
            output_template,
            "--yes-playlist",
            "--ignore-errors",  # Continue on errors
            "--no-overwrites",  # Skip existing
            "--add-metadata",
            "--embed-thumbnail",
            "--download-archive",
            str(self.archive_path),
            "--print",
            "after_move:%(filepath)s",  # Print filepath after download
            url,
        ]

        results = []
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

            current = 0
            for line in process.stdout:
                line = line.strip()
                if line and Path(line).exists():
                    current += 1
                    filepath = Path(line)
                    title = filepath.stem

                    if progress_callback:
                        progress_callback(title, current, info.track_count)

                    results.append(
                        DownloadResult(
                            title=title,
                            artist=None,  # Could extract from metadata
                            filepath=filepath,
                            status=DownloadStatus.SUCCESS,
                        )
                    )

            process.wait()

            # Check for skipped tracks (already in archive)
            skipped_count = info.track_count - len(results)
            if skipped_count > 0:
                for _ in range(skipped_count):
                    results.append(
                        DownloadResult(
                            title="(skipped - already downloaded)",
                            artist=None,
                            filepath=None,
                            status=DownloadStatus.SKIPPED,
                        )
                    )

        except FileNotFoundError:
            raise RuntimeError("yt-dlp not found. Please install it: pip install yt-dlp")

        return results

    def download_single(
        self,
        url_or_search: str,
        output_name: Optional[str] = None,
    ) -> DownloadResult:
        """
        Download a single video/audio.

        Args:
            url_or_search: YouTube URL or search query (prefix with 'ytsearch:').
            output_name: Optional output filename (without extension).

        Returns:
            DownloadResult object.
        """
        if output_name:
            output_template = str(self.output_dir / f"{output_name}.%(ext)s")
        else:
            output_template = str(self.output_dir / "%(title)s.%(ext)s")

        command = _get_ytdlp_command() + [
            "-x",
            "--audio-format",
            self.audio_format,
            "--audio-quality",
            self.audio_quality,
            "-o",
            output_template,
            "--no-playlist",  # Don't download playlist if URL points to one
            "--add-metadata",
            "--embed-thumbnail",
            "--print",
            "after_move:%(filepath)s",
            url_or_search,
        ]

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
            )

            # Parse output for filepath
            filepath = None
            for line in result.stdout.strip().split("\n"):
                if line and Path(line).exists():
                    filepath = Path(line)
                    break

            if filepath:
                return DownloadResult(
                    title=filepath.stem,
                    artist=None,
                    filepath=filepath,
                    status=DownloadStatus.SUCCESS,
                )
            else:
                return DownloadResult(
                    title=url_or_search,
                    artist=None,
                    filepath=None,
                    status=DownloadStatus.FAILED,
                    error=result.stderr or "Unknown error",
                )

        except FileNotFoundError:
            raise RuntimeError("yt-dlp not found. Please install it: pip install yt-dlp")

    def search_and_download(
        self,
        query: str,
        output_name: Optional[str] = None,
    ) -> DownloadResult:
        """
        Search YouTube and download the best match.

        Args:
            query: Search query.
            output_name: Optional output filename.

        Returns:
            DownloadResult object.
        """
        search_url = f"ytsearch1:{query}"
        return self.download_single(search_url, output_name)

    @staticmethod
    def _sanitize_filename(name: str) -> str:
        """Remove invalid characters from filename."""
        # Remove invalid Windows filename characters
        sanitized = re.sub(r'[<>:"/\\|?*]', "", name)
        # Replace multiple spaces with single space
        sanitized = re.sub(r"\s+", " ", sanitized)
        # Trim and limit length
        return sanitized.strip()[:200]
