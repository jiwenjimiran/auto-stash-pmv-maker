"""Extract video clips from Stash scenes based on markers."""

import re
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional, Callable

from .client import SceneMarker
from ..utils.ffmpeg import run_ffmpeg, get_video_info


@dataclass
class ExtractedClip:
    """An extracted video clip."""

    path: Path
    marker_id: str
    scene_id: str
    start_seconds: float
    duration: float
    tags: List[str]
    width: int
    height: int


class ClipExtractor:
    """Extract video clips from scenes based on markers."""

    def __init__(
        self,
        output_dir: Path,
        ffmpeg_path: str = "ffmpeg",
        target_width: int = 640,
        target_height: int = 1080,
        default_duration: float = 4.0,
    ):
        """
        Initialize the clip extractor.

        Args:
            output_dir: Directory to save extracted clips.
            ffmpeg_path: Path to FFmpeg binary.
            target_width: Target width for clips (for vertical panel).
            target_height: Target height for clips.
            default_duration: Default clip duration if marker has no end_seconds.
        """
        self.output_dir = Path(output_dir)
        self.ffmpeg_path = ffmpeg_path
        self.target_width = target_width
        self.target_height = target_height
        self.default_duration = default_duration
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def extract_from_marker(
        self,
        marker: SceneMarker,
        duration_override: Optional[float] = None,
    ) -> Optional[ExtractedClip]:
        """
        Extract a clip from a scene based on a marker.

        Args:
            marker: SceneMarker to extract clip from.
            duration_override: Override the marker's duration.

        Returns:
            ExtractedClip object or None if extraction failed.
        """
        # Get source file
        source_file = marker.scene.primary_file
        if not source_file or not source_file.path.exists():
            return None

        # Calculate duration
        if duration_override:
            duration = duration_override
        elif marker.end_seconds is not None and marker.end_seconds > marker.seconds:
            duration = marker.end_seconds - marker.seconds
        else:
            duration = self.default_duration

        # Ensure we don't exceed video length
        max_duration = source_file.duration - marker.seconds
        if max_duration <= 0:
            return None
        duration = min(duration, max_duration)

        # Generate output filename
        safe_name = self._sanitize_filename(
            f"marker_{marker.id}_{marker.primary_tag.name}"
        )
        output_path = self.output_dir / f"{safe_name}.mp4"

        try:
            # Build FFmpeg filter for resize/crop to vertical
            # Scale to cover target dimensions, then crop to exact size
            filter_complex = (
                f"scale={self.target_width}:{self.target_height}"
                f":force_original_aspect_ratio=increase,"
                f"crop={self.target_width}:{self.target_height}"
            )

            args = [
                "-y",
                "-ss",
                str(marker.seconds),
                "-i",
                str(source_file.path),
                "-t",
                str(duration),
                "-vf",
                filter_complex,
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "23",
                "-an",  # No audio
                str(output_path),
            ]

            run_ffmpeg(args, self.ffmpeg_path)

            return ExtractedClip(
                path=output_path,
                marker_id=marker.id,
                scene_id=marker.scene.id,
                start_seconds=marker.seconds,
                duration=duration,
                tags=marker.all_tag_names,
                width=self.target_width,
                height=self.target_height,
            )

        except Exception:
            return None

    def extract_from_markers(
        self,
        markers: List[SceneMarker],
        max_clips: Optional[int] = None,
        duration_override: Optional[float] = None,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> List[ExtractedClip]:
        """
        Extract clips from multiple markers.

        Args:
            markers: List of SceneMarkers to extract clips from.
            max_clips: Maximum number of clips to extract.
            duration_override: Override duration for all clips.
            progress_callback: Optional callback(marker_title, current, total).

        Returns:
            List of ExtractedClip objects.
        """
        clips = []
        total = len(markers) if max_clips is None else min(len(markers), max_clips)

        for i, marker in enumerate(markers[:total]):
            if progress_callback:
                title = marker.title or marker.primary_tag.name
                progress_callback(title, i + 1, total)

            clip = self.extract_from_marker(marker, duration_override)
            if clip:
                clips.append(clip)

        return clips

    def extract_random_clips(
        self,
        markers: List[SceneMarker],
        count: int,
        duration_override: Optional[float] = None,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> List[ExtractedClip]:
        """
        Extract random clips from markers.

        Args:
            markers: List of SceneMarkers to choose from.
            count: Number of clips to extract.
            duration_override: Override duration for all clips.
            progress_callback: Optional callback(marker_title, current, total).

        Returns:
            List of ExtractedClip objects.
        """
        import random

        # Shuffle and select
        selected = random.sample(markers, min(count, len(markers)))

        return self.extract_from_markers(
            selected,
            max_clips=count,
            duration_override=duration_override,
            progress_callback=progress_callback,
        )

    @staticmethod
    def _sanitize_filename(name: str) -> str:
        """Remove invalid characters from filename."""
        sanitized = re.sub(r'[<>:"/\\|?*]', "", name)
        sanitized = re.sub(r"\s+", "_", sanitized)
        return sanitized.strip()[:100]
