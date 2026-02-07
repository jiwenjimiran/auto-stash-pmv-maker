"""Configuration management for PMV Creator."""

import os
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv


@dataclass
class Config:
    """Application configuration loaded from environment variables."""

    # Stash
    stash_url: str
    stash_api_key: str

    # Paths
    audio_output_dir: Path
    audio_tracks_dir: Path
    clips_dir: Path
    output_dir: Path

    # FFmpeg
    ffmpeg_path: str

    # PMV Settings
    default_clip_duration: float
    beats_per_clip: int
    video_width: int
    video_height: int

    @property
    def panel_width(self) -> int:
        """Width of each panel in the three-panel layout."""
        return self.video_width // 3

    @property
    def stash_graphql_url(self) -> str:
        """Full URL to Stash GraphQL endpoint."""
        return f"{self.stash_url.rstrip('/')}/graphql"

    def ensure_directories(self) -> None:
        """Create output directories if they don't exist."""
        self.audio_output_dir.mkdir(parents=True, exist_ok=True)
        self.audio_tracks_dir.mkdir(parents=True, exist_ok=True)
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def load(cls, env_file: Optional[Path] = None) -> "Config":
        """
        Load configuration from environment variables.

        Args:
            env_file: Path to .env file. If None, searches in current directory
                     and parent directories.

        Returns:
            Config instance with loaded values.

        Raises:
            ValueError: If required configuration is missing.
        """
        # Find and load .env file
        if env_file:
            load_dotenv(env_file)
        else:
            # Try to find .env in current or parent directories
            current = Path.cwd()
            for path in [current] + list(current.parents):
                env_path = path / ".env"
                if env_path.exists():
                    load_dotenv(env_path)
                    break
            else:
                # No .env found, try default location
                default_env = Path(".env")
                if default_env.exists():
                    load_dotenv(default_env)

        # Load values with defaults
        stash_url = os.getenv("STASH_URL", "http://localhost:9999")
        stash_api_key = os.getenv("STASH_API_KEY", "")

        audio_output_dir = Path(
            os.getenv("AUDIO_OUTPUT_DIR", "./audio_downloads")
        )
        audio_tracks_dir = Path(
            os.getenv("AUDIO_TRACKS_DIR", "./audio_tracks")
        )
        clips_dir = Path(os.getenv("CLIPS_DIR", "./clips"))
        output_dir = Path(os.getenv("OUTPUT_DIR", "./output"))

        ffmpeg_path = os.getenv("FFMPEG_PATH", "ffmpeg")

        default_clip_duration = float(os.getenv("DEFAULT_CLIP_DURATION", "4.0"))
        beats_per_clip = int(os.getenv("BEATS_PER_CLIP", "4"))
        video_width = int(os.getenv("VIDEO_WIDTH", "1920"))
        video_height = int(os.getenv("VIDEO_HEIGHT", "1080"))

        config = cls(
            stash_url=stash_url,
            stash_api_key=stash_api_key,
            audio_output_dir=audio_output_dir,
            audio_tracks_dir=audio_tracks_dir,
            clips_dir=clips_dir,
            output_dir=output_dir,
            ffmpeg_path=ffmpeg_path,
            default_clip_duration=default_clip_duration,
            beats_per_clip=beats_per_clip,
            video_width=video_width,
            video_height=video_height,
        )

        return config

    def validate_stash_api_key(self) -> bool:
        """Check if Stash API key is configured."""
        return bool(self.stash_api_key)


# Global config instance (lazy loaded)
_config: Optional[Config] = None


def get_config() -> Config:
    """Get the global configuration instance."""
    global _config
    if _config is None:
        _config = Config.load()
    return _config
