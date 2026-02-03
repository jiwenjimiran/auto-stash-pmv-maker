"""FFmpeg utility functions."""

import subprocess
import json
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, List


@dataclass
class VideoInfo:
    """Information about a video file."""

    path: Path
    duration: float
    width: int
    height: int
    fps: float
    codec: str
    bitrate: Optional[int] = None

    @property
    def aspect_ratio(self) -> float:
        """Calculate aspect ratio."""
        if self.height == 0:
            return 0
        return self.width / self.height

    @property
    def is_vertical(self) -> bool:
        """Check if video is vertical (portrait)."""
        return self.height > self.width


def get_video_info(video_path: Path, ffprobe_path: str = "ffprobe") -> Optional[VideoInfo]:
    """
    Get information about a video file using ffprobe.

    Args:
        video_path: Path to the video file.
        ffprobe_path: Path to ffprobe binary.

    Returns:
        VideoInfo object or None if failed.
    """
    command = [
        ffprobe_path,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]

    try:
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)

        # Find video stream
        video_stream = None
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                video_stream = stream
                break

        if not video_stream:
            return None

        format_info = data.get("format", {})

        # Parse FPS (can be in format "30/1" or "29.97")
        fps_str = video_stream.get("r_frame_rate", "30/1")
        if "/" in fps_str:
            num, den = fps_str.split("/")
            fps = float(num) / float(den) if float(den) != 0 else 30.0
        else:
            fps = float(fps_str)

        return VideoInfo(
            path=video_path,
            duration=float(format_info.get("duration", 0)),
            width=int(video_stream.get("width", 0)),
            height=int(video_stream.get("height", 0)),
            fps=fps,
            codec=video_stream.get("codec_name", "unknown"),
            bitrate=int(format_info.get("bit_rate", 0)) if format_info.get("bit_rate") else None,
        )

    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError):
        return None


def run_ffmpeg(
    args: List[str],
    ffmpeg_path: str = "ffmpeg",
    capture_output: bool = True,
) -> subprocess.CompletedProcess:
    """
    Run an FFmpeg command.

    Args:
        args: FFmpeg arguments (without the 'ffmpeg' command itself).
        ffmpeg_path: Path to FFmpeg binary.
        capture_output: Whether to capture stdout/stderr.

    Returns:
        CompletedProcess instance.

    Raises:
        subprocess.CalledProcessError: If FFmpeg returns non-zero exit code.
        FileNotFoundError: If FFmpeg is not found.
    """
    command = [ffmpeg_path] + args

    return subprocess.run(
        command,
        capture_output=capture_output,
        text=True,
        check=True,
    )


def extract_clip(
    source_path: Path,
    output_path: Path,
    start_seconds: float,
    duration: float,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """
    Extract a clip from a video file.

    Args:
        source_path: Path to source video.
        output_path: Path for output clip.
        start_seconds: Start time in seconds.
        duration: Duration in seconds.
        ffmpeg_path: Path to FFmpeg binary.

    Returns:
        Path to the output file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    args = [
        "-y",  # Overwrite output
        "-ss",
        str(start_seconds),
        "-i",
        str(source_path),
        "-t",
        str(duration),
        "-c",
        "copy",  # Stream copy for speed
        str(output_path),
    ]

    run_ffmpeg(args, ffmpeg_path)
    return output_path


def resize_video(
    source_path: Path,
    output_path: Path,
    width: int,
    height: int,
    ffmpeg_path: str = "ffmpeg",
    crop_to_fill: bool = True,
) -> Path:
    """
    Resize a video to specific dimensions.

    Args:
        source_path: Path to source video.
        output_path: Path for output video.
        width: Target width.
        height: Target height.
        ffmpeg_path: Path to FFmpeg binary.
        crop_to_fill: If True, crop to fill the target dimensions.
                     If False, pad with black bars.

    Returns:
        Path to the output file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if crop_to_fill:
        # Scale to cover, then crop to exact dimensions
        filter_complex = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}"
        )
    else:
        # Scale to fit, then pad with black
        filter_complex = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
        )

    args = [
        "-y",
        "-i",
        str(source_path),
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

    run_ffmpeg(args, ffmpeg_path)
    return output_path


def concatenate_videos(
    video_paths: List[Path],
    output_path: Path,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """
    Concatenate multiple videos into one.

    Args:
        video_paths: List of video file paths.
        output_path: Path for output video.
        ffmpeg_path: Path to FFmpeg binary.

    Returns:
        Path to the output file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Create concat file
    concat_file = output_path.parent / f".concat_{output_path.stem}.txt"

    with open(concat_file, "w") as f:
        for video_path in video_paths:
            # Escape single quotes in path
            escaped_path = str(video_path).replace("'", "'\\''")
            f.write(f"file '{escaped_path}'\n")

    try:
        args = [
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            str(output_path),
        ]

        run_ffmpeg(args, ffmpeg_path)
        return output_path

    finally:
        # Clean up concat file
        if concat_file.exists():
            concat_file.unlink()


def add_audio_to_video(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """
    Add audio track to a video.

    Args:
        video_path: Path to video file.
        audio_path: Path to audio file.
        output_path: Path for output video.
        ffmpeg_path: Path to FFmpeg binary.

    Returns:
        Path to the output file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    args = [
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        str(output_path),
    ]

    run_ffmpeg(args, ffmpeg_path)
    return output_path
