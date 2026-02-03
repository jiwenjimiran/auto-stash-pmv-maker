"""Three-panel video compositor using FFmpeg."""

import subprocess
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

from .timeline import TimelineSegment
from ..utils.ffmpeg import run_ffmpeg


@dataclass
class CompositorSettings:
    """Settings for the compositor."""

    output_width: int = 1920
    output_height: int = 1080
    fps: int = 30
    video_codec: str = "libx264"
    preset: str = "fast"
    crf: int = 23  # Quality (0-51, lower = better)

    @property
    def panel_width(self) -> int:
        """Width of each panel."""
        return self.output_width // 3


class ThreePanelCompositor:
    """Compose three video clips side by side."""

    def __init__(
        self,
        settings: Optional[CompositorSettings] = None,
        ffmpeg_path: str = "ffmpeg",
    ):
        """
        Initialize the compositor.

        Args:
            settings: CompositorSettings instance. Uses defaults if not provided.
            ffmpeg_path: Path to FFmpeg binary.
        """
        self.settings = settings or CompositorSettings()
        self.ffmpeg_path = ffmpeg_path

    def compose_segment(
        self,
        segment: TimelineSegment,
        output_path: Path,
    ) -> Path:
        """
        Compose a single timeline segment (three clips side by side).

        Args:
            segment: TimelineSegment with three clip assignments.
            output_path: Path for the output video.

        Returns:
            Path to the output video.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)

        left_clip = segment.clips[0].clip_path
        center_clip = segment.clips[1].clip_path
        right_clip = segment.clips[2].clip_path

        return self.compose_three_clips(
            left_clip=left_clip,
            center_clip=center_clip,
            right_clip=right_clip,
            duration=segment.duration,
            output_path=output_path,
        )

    def compose_three_clips(
        self,
        left_clip: Path,
        center_clip: Path,
        right_clip: Path,
        duration: float,
        output_path: Path,
    ) -> Path:
        """
        Compose three clips side by side.

        Args:
            left_clip: Path to left panel video.
            center_clip: Path to center panel video.
            right_clip: Path to right panel video.
            duration: Duration of the output segment.
            output_path: Path for output video.

        Returns:
            Path to the output video.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)

        s = self.settings
        pw = s.panel_width

        # FFmpeg filter complex:
        # 1. Scale each input to panel size
        # 2. Stack horizontally
        filter_complex = (
            f"[0:v]scale={pw}:{s.output_height}:force_original_aspect_ratio=decrease,"
            f"pad={pw}:{s.output_height}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1[v0];"
            f"[1:v]scale={pw}:{s.output_height}:force_original_aspect_ratio=decrease,"
            f"pad={pw}:{s.output_height}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1[v1];"
            f"[2:v]scale={pw}:{s.output_height}:force_original_aspect_ratio=decrease,"
            f"pad={pw}:{s.output_height}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1[v2];"
            f"[v0][v1][v2]hstack=inputs=3[v]"
        )

        args = [
            "-y",
            "-i", str(left_clip),
            "-i", str(center_clip),
            "-i", str(right_clip),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-t", str(duration),
            "-r", str(s.fps),
            "-c:v", s.video_codec,
            "-preset", s.preset,
            "-crf", str(s.crf),
            "-pix_fmt", "yuv420p",
            str(output_path),
        ]

        run_ffmpeg(args, self.ffmpeg_path)
        return output_path

    def compose_with_loop(
        self,
        left_clip: Path,
        center_clip: Path,
        right_clip: Path,
        duration: float,
        output_path: Path,
    ) -> Path:
        """
        Compose three clips, looping them if they're shorter than duration.

        Args:
            left_clip: Path to left panel video.
            center_clip: Path to center panel video.
            right_clip: Path to right panel video.
            duration: Duration of the output segment.
            output_path: Path for output video.

        Returns:
            Path to the output video.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)

        s = self.settings
        pw = s.panel_width

        # Use -stream_loop to loop inputs, then trim to duration
        filter_complex = (
            f"[0:v]loop=loop=-1:size=32767:start=0,scale={pw}:{s.output_height}"
            f":force_original_aspect_ratio=decrease,"
            f"pad={pw}:{s.output_height}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1,trim=duration={duration}[v0];"
            f"[1:v]loop=loop=-1:size=32767:start=0,scale={pw}:{s.output_height}"
            f":force_original_aspect_ratio=decrease,"
            f"pad={pw}:{s.output_height}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1,trim=duration={duration}[v1];"
            f"[2:v]loop=loop=-1:size=32767:start=0,scale={pw}:{s.output_height}"
            f":force_original_aspect_ratio=decrease,"
            f"pad={pw}:{s.output_height}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1,trim=duration={duration}[v2];"
            f"[v0][v1][v2]hstack=inputs=3[v]"
        )

        args = [
            "-y",
            "-i", str(left_clip),
            "-i", str(center_clip),
            "-i", str(right_clip),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-r", str(s.fps),
            "-c:v", s.video_codec,
            "-preset", s.preset,
            "-crf", str(s.crf),
            "-pix_fmt", "yuv420p",
            str(output_path),
        ]

        run_ffmpeg(args, self.ffmpeg_path)
        return output_path
