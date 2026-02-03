"""Beat detection using librosa."""

from pathlib import Path
from dataclasses import dataclass
from typing import List, Tuple, Optional

import numpy as np


@dataclass
class BeatInfo:
    """Information about detected beats in an audio file."""

    timestamps: np.ndarray  # Beat times in seconds
    tempo: float  # Estimated BPM
    duration: float  # Total audio duration in seconds

    @property
    def beat_count(self) -> int:
        """Number of detected beats."""
        return len(self.timestamps)

    @property
    def average_beat_interval(self) -> float:
        """Average time between beats in seconds."""
        if self.beat_count < 2:
            return 0
        return float(np.mean(np.diff(self.timestamps)))


@dataclass
class BeatInterval:
    """A time interval between beats."""

    start: float  # Start time in seconds
    end: float  # End time in seconds
    beat_index: int  # Index of the starting beat

    @property
    def duration(self) -> float:
        """Duration of this interval."""
        return self.end - self.start


class BeatDetector:
    """Detect beats in audio files using librosa."""

    def __init__(self, hop_length: int = 512):
        """
        Initialize the beat detector.

        Args:
            hop_length: Number of samples between successive frames.
                       Lower values give more precision but slower processing.
        """
        self.hop_length = hop_length

    def detect_beats(self, audio_path: Path) -> BeatInfo:
        """
        Detect beats in an audio file.

        Args:
            audio_path: Path to the audio file (M4A, MP3, etc.).

        Returns:
            BeatInfo object with beat timestamps and tempo.

        Raises:
            FileNotFoundError: If audio file doesn't exist.
            ImportError: If librosa is not installed.
        """
        try:
            import librosa
        except ImportError:
            raise ImportError(
                "librosa is required for beat detection. "
                "Install with: pip install librosa"
            )

        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        # Load audio file
        y, sr = librosa.load(str(audio_path), sr=None)
        duration = librosa.get_duration(y=y, sr=sr)

        # Detect tempo and beats
        tempo, beat_frames = librosa.beat.beat_track(
            y=y,
            sr=sr,
            hop_length=self.hop_length,
        )

        # Handle tempo as potentially array or scalar
        if isinstance(tempo, np.ndarray):
            tempo = float(tempo[0]) if len(tempo) > 0 else 120.0
        else:
            tempo = float(tempo)

        # Convert frames to timestamps
        beat_times = librosa.frames_to_time(
            beat_frames,
            sr=sr,
            hop_length=self.hop_length,
        )

        return BeatInfo(
            timestamps=beat_times,
            tempo=tempo,
            duration=duration,
        )

    def get_beat_intervals(
        self,
        beat_info: BeatInfo,
        beats_per_interval: int = 4,
    ) -> List[BeatInterval]:
        """
        Group beats into intervals.

        Args:
            beat_info: BeatInfo from detect_beats().
            beats_per_interval: Number of beats per interval.

        Returns:
            List of BeatInterval objects.
        """
        intervals = []
        timestamps = beat_info.timestamps

        for i in range(0, len(timestamps) - beats_per_interval, beats_per_interval):
            intervals.append(
                BeatInterval(
                    start=float(timestamps[i]),
                    end=float(timestamps[i + beats_per_interval]),
                    beat_index=i,
                )
            )

        # Handle remaining beats at the end
        if len(timestamps) > 0:
            last_full_interval = (len(timestamps) // beats_per_interval) * beats_per_interval
            if last_full_interval < len(timestamps) - 1:
                intervals.append(
                    BeatInterval(
                        start=float(timestamps[last_full_interval]),
                        end=float(timestamps[-1]) if len(timestamps) > last_full_interval else beat_info.duration,
                        beat_index=last_full_interval,
                    )
                )

        return intervals

    def get_beat_times_in_range(
        self,
        beat_info: BeatInfo,
        start: float,
        end: float,
    ) -> List[float]:
        """
        Get beat timestamps within a time range.

        Args:
            beat_info: BeatInfo from detect_beats().
            start: Start time in seconds.
            end: End time in seconds.

        Returns:
            List of beat timestamps in the range.
        """
        return [
            float(t) for t in beat_info.timestamps
            if start <= t < end
        ]

    def estimate_beats_per_bar(self, beat_info: BeatInfo) -> int:
        """
        Estimate beats per bar based on tempo.

        Most music is in 4/4 time, but this provides a reasonable estimate.

        Args:
            beat_info: BeatInfo from detect_beats().

        Returns:
            Estimated beats per bar (usually 4).
        """
        # Most popular music is in 4/4 time
        # For very fast tempos (>150 BPM), beats might be double-counted
        if beat_info.tempo > 150:
            return 8
        return 4


def analyze_audio(audio_path: Path, beats_per_clip: int = 4) -> Tuple[BeatInfo, List[BeatInterval]]:
    """
    Convenience function to analyze audio and get beat intervals.

    Args:
        audio_path: Path to audio file.
        beats_per_clip: Number of beats per clip interval.

    Returns:
        Tuple of (BeatInfo, List[BeatInterval]).
    """
    detector = BeatDetector()
    beat_info = detector.detect_beats(audio_path)
    intervals = detector.get_beat_intervals(beat_info, beats_per_clip)
    return beat_info, intervals
