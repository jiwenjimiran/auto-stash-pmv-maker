"""Spotify playlist importer using Exportify CSV files."""

import csv
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional, Callable

from .youtube_downloader import YouTubeDownloader, DownloadResult, DownloadStatus


@dataclass
class SpotifyTrack:
    """Track information from Spotify export."""

    uri: str
    name: str
    artist: str
    album: str
    duration_ms: int

    @property
    def duration_seconds(self) -> float:
        return self.duration_ms / 1000.0

    @property
    def search_query(self) -> str:
        """Generate YouTube search query for this track."""
        return f"{self.artist} - {self.name} audio"


class SpotifyImporter:
    """Import and download tracks from Exportify CSV files."""

    # Common Exportify CSV column names
    COLUMN_MAPPINGS = {
        "uri": ["Spotify URI", "URI", "spotify_uri"],
        "name": ["Track Name", "Name", "track_name", "title"],
        "artist": ["Artist Name(s)", "Artist", "artist_name", "artists"],
        "album": ["Album Name", "Album", "album_name"],
        "duration": ["Duration (ms)", "duration_ms", "Duration"],
    }

    def __init__(
        self,
        output_dir: Path,
        youtube_downloader: Optional[YouTubeDownloader] = None,
    ):
        """
        Initialize the importer.

        Args:
            output_dir: Directory to save downloaded files.
            youtube_downloader: Optional YouTubeDownloader instance.
                               If not provided, one will be created.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        if youtube_downloader:
            self.yt_downloader = youtube_downloader
        else:
            self.yt_downloader = YouTubeDownloader(output_dir)

    def parse_csv(self, csv_path: Path) -> List[SpotifyTrack]:
        """
        Parse an Exportify CSV file.

        Args:
            csv_path: Path to the CSV file.

        Returns:
            List of SpotifyTrack objects.

        Raises:
            FileNotFoundError: If CSV file doesn't exist.
            ValueError: If CSV format is not recognized.
        """
        csv_path = Path(csv_path)
        if not csv_path.exists():
            raise FileNotFoundError(f"CSV file not found: {csv_path}")

        tracks = []

        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)

            # Map actual column names to our expected names
            column_map = self._detect_columns(reader.fieldnames or [])

            for row in reader:
                try:
                    uri = self._get_value(row, column_map.get("uri"), "")
                    name = self._get_value(row, column_map.get("name"), "")
                    artist = self._get_value(row, column_map.get("artist"), "")
                    album = self._get_value(row, column_map.get("album"), "")
                    duration_str = self._get_value(row, column_map.get("duration"), "0")

                    # Skip rows without essential info
                    if not name:
                        continue

                    # Parse duration (might be in ms or have commas)
                    try:
                        duration_ms = int(duration_str.replace(",", ""))
                    except ValueError:
                        duration_ms = 0

                    tracks.append(
                        SpotifyTrack(
                            uri=uri,
                            name=name,
                            artist=artist,
                            album=album,
                            duration_ms=duration_ms,
                        )
                    )
                except Exception:
                    # Skip malformed rows
                    continue

        return tracks

    def _detect_columns(self, fieldnames: List[str]) -> dict:
        """Detect which columns map to which fields."""
        column_map = {}

        for field, possible_names in self.COLUMN_MAPPINGS.items():
            for col in fieldnames:
                if col in possible_names or col.lower() in [n.lower() for n in possible_names]:
                    column_map[field] = col
                    break

        return column_map

    @staticmethod
    def _get_value(row: dict, column: Optional[str], default: str = "") -> str:
        """Safely get a value from a row."""
        if column and column in row:
            return row[column] or default
        return default

    def download_from_csv(
        self,
        csv_path: Path,
        playlist_name: Optional[str] = None,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        skip_existing: bool = True,
    ) -> List[DownloadResult]:
        """
        Download all tracks from an Exportify CSV via YouTube search.

        Args:
            csv_path: Path to the Exportify CSV file.
            playlist_name: Optional name for the playlist subdirectory.
                          Defaults to CSV filename.
            progress_callback: Optional callback(title, current, total) for progress.
            skip_existing: Skip tracks that already exist in output directory.

        Returns:
            List of DownloadResult objects.
        """
        tracks = self.parse_csv(csv_path)

        if not tracks:
            return []

        # Determine output directory
        if playlist_name:
            playlist_dir = self.output_dir / self._sanitize_dirname(playlist_name)
        else:
            playlist_dir = self.output_dir / self._sanitize_dirname(csv_path.stem)

        playlist_dir.mkdir(parents=True, exist_ok=True)

        # Create a downloader for this playlist
        downloader = YouTubeDownloader(playlist_dir)

        results = []
        total = len(tracks)

        for i, track in enumerate(tracks, 1):
            if progress_callback:
                progress_callback(f"{track.artist} - {track.name}", i, total)

            # Generate output filename
            output_name = self._sanitize_dirname(f"{track.artist} - {track.name}")

            # Check if already exists
            expected_path = playlist_dir / f"{output_name}.m4a"
            if skip_existing and expected_path.exists():
                results.append(
                    DownloadResult(
                        title=track.name,
                        artist=track.artist,
                        filepath=expected_path,
                        status=DownloadStatus.SKIPPED,
                    )
                )
                continue

            # Search and download from YouTube
            result = downloader.search_and_download(
                query=track.search_query,
                output_name=output_name,
            )

            # Update result with Spotify metadata
            result.title = track.name
            result.artist = track.artist

            results.append(result)

        return results

    @staticmethod
    def _sanitize_dirname(name: str) -> str:
        """Remove invalid characters from directory/file name."""
        import re

        # Remove invalid Windows filename characters
        sanitized = re.sub(r'[<>:"/\\|?*]', "", name)
        # Replace multiple spaces with single space
        sanitized = re.sub(r"\s+", " ", sanitized)
        # Trim and limit length
        return sanitized.strip()[:200]
