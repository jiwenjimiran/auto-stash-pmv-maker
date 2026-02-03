"""PMV rendering - compositing and final output."""

import tempfile
import shutil
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional, Callable

from .timeline import Timeline, TimelineSegment
from .compositor import ThreePanelCompositor, CompositorSettings
from ..utils.ffmpeg import concatenate_videos, add_audio_to_video


@dataclass
class RenderProgress:
    """Progress information for rendering."""

    current_segment: int
    total_segments: int
    phase: str  # "compositing", "concatenating", "adding_audio"

    @property
    def percent(self) -> float:
        if self.total_segments == 0:
            return 0.0
        return (self.current_segment / self.total_segments) * 100


class PMVRenderer:
    """Render a complete PMV from a timeline."""

    def __init__(
        self,
        compositor_settings: Optional[CompositorSettings] = None,
        ffmpeg_path: str = "ffmpeg",
        temp_dir: Optional[Path] = None,
        keep_temp_files: bool = False,
    ):
        """
        Initialize the renderer.

        Args:
            compositor_settings: Settings for video composition.
            ffmpeg_path: Path to FFmpeg binary.
            temp_dir: Directory for temporary files. Uses system temp if not provided.
            keep_temp_files: If True, don't delete temporary files after rendering.
        """
        self.compositor = ThreePanelCompositor(compositor_settings, ffmpeg_path)
        self.ffmpeg_path = ffmpeg_path
        self.temp_dir = temp_dir
        self.keep_temp_files = keep_temp_files

    def render(
        self,
        timeline: Timeline,
        output_path: Path,
        progress_callback: Optional[Callable[[RenderProgress], None]] = None,
    ) -> Path:
        """
        Render a complete PMV from a timeline.

        Args:
            timeline: Timeline object with segments and audio path.
            output_path: Path for the final output video.
            progress_callback: Optional callback for progress updates.

        Returns:
            Path to the rendered video.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Create temp directory for segment files
        if self.temp_dir:
            work_dir = self.temp_dir
            work_dir.mkdir(parents=True, exist_ok=True)
            cleanup_dir = False
        else:
            work_dir = Path(tempfile.mkdtemp(prefix="pmv_render_"))
            cleanup_dir = not self.keep_temp_files

        try:
            # Phase 1: Composite each segment
            segment_files = []
            total = len(timeline.segments)

            for i, segment in enumerate(timeline.segments):
                if progress_callback:
                    progress_callback(
                        RenderProgress(
                            current_segment=i + 1,
                            total_segments=total,
                            phase="compositing",
                        )
                    )

                segment_path = work_dir / f"segment_{i:06d}.mp4"
                self.compositor.compose_segment(segment, segment_path)
                segment_files.append(segment_path)

            # Phase 2: Concatenate all segments
            if progress_callback:
                progress_callback(
                    RenderProgress(
                        current_segment=total,
                        total_segments=total,
                        phase="concatenating",
                    )
                )

            video_only_path = work_dir / "video_only.mp4"
            concatenate_videos(segment_files, video_only_path, self.ffmpeg_path)

            # Phase 3: Add audio
            if timeline.audio_path and timeline.audio_path.exists():
                if progress_callback:
                    progress_callback(
                        RenderProgress(
                            current_segment=total,
                            total_segments=total,
                            phase="adding_audio",
                        )
                    )

                add_audio_to_video(
                    video_only_path,
                    timeline.audio_path,
                    output_path,
                    self.ffmpeg_path,
                )
            else:
                # No audio, just copy the video
                shutil.copy2(video_only_path, output_path)

            return output_path

        finally:
            # Cleanup temp files
            if cleanup_dir and work_dir.exists():
                shutil.rmtree(work_dir, ignore_errors=True)

    def render_preview(
        self,
        timeline: Timeline,
        output_path: Path,
        max_segments: int = 10,
        progress_callback: Optional[Callable[[RenderProgress], None]] = None,
    ) -> Path:
        """
        Render a preview of the PMV (limited segments).

        Args:
            timeline: Timeline object.
            output_path: Path for the preview video.
            max_segments: Maximum number of segments to include.
            progress_callback: Optional callback for progress updates.

        Returns:
            Path to the preview video.
        """
        # Create a truncated timeline for preview
        preview_timeline = Timeline(
            segments=timeline.segments[:max_segments],
            audio_path=timeline.audio_path,
            total_duration=sum(s.duration for s in timeline.segments[:max_segments]),
        )

        return self.render(preview_timeline, output_path, progress_callback)


def render_pmv(
    timeline: Timeline,
    output_path: Path,
    ffmpeg_path: str = "ffmpeg",
    progress_callback: Optional[Callable[[RenderProgress], None]] = None,
) -> Path:
    """
    Convenience function to render a PMV.

    Args:
        timeline: Timeline object with segments and audio.
        output_path: Path for the output video.
        ffmpeg_path: Path to FFmpeg binary.
        progress_callback: Optional progress callback.

    Returns:
        Path to the rendered video.
    """
    renderer = PMVRenderer(ffmpeg_path=ffmpeg_path)
    return renderer.render(timeline, output_path, progress_callback)
