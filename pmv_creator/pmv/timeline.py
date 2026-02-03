"""Timeline builder for mapping beats to clips."""

import random
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
from enum import Enum

from .beat_detector import BeatInterval


class SwapPattern(Enum):
    """Pattern for swapping clips between panels."""

    RANDOM = "random"  # Random panels swap each interval
    SEQUENTIAL = "sequential"  # Cycle through panels in order
    ALL = "all"  # All panels swap simultaneously
    ALTERNATING = "alternating"  # Alternate between swapping odd/even panels


@dataclass
class ClipAssignment:
    """Assignment of a clip to a panel for a time period."""

    panel: int  # 0 = left, 1 = center, 2 = right
    clip_path: Path
    start_time: float
    duration: float


@dataclass
class TimelineSegment:
    """A segment of the timeline with three panel assignments."""

    start_time: float
    duration: float
    clips: Tuple[ClipAssignment, ClipAssignment, ClipAssignment]  # 3 panels

    @property
    def end_time(self) -> float:
        return self.start_time + self.duration


@dataclass
class Timeline:
    """Complete timeline for a PMV."""

    segments: List[TimelineSegment] = field(default_factory=list)
    audio_path: Optional[Path] = None
    total_duration: float = 0.0

    @property
    def segment_count(self) -> int:
        return len(self.segments)


class TimelineBuilder:
    """Build a timeline mapping beat intervals to clips."""

    def __init__(
        self,
        clips: List[Path],
        swap_pattern: SwapPattern = SwapPattern.RANDOM,
        panels_to_swap: int = 1,  # How many panels to swap per interval
    ):
        """
        Initialize the timeline builder.

        Args:
            clips: List of clip file paths.
            swap_pattern: Pattern for swapping clips between panels.
            panels_to_swap: Number of panels to swap per interval (1-3).
        """
        if not clips:
            raise ValueError("At least one clip is required")

        self.all_clips = list(clips)
        self.swap_pattern = swap_pattern
        self.panels_to_swap = max(1, min(3, panels_to_swap))

        # Clip pool for drawing new clips
        self._clip_pool: List[Path] = []
        self._refill_pool()

        # State for sequential swapping
        self._swap_index = 0

    def _refill_pool(self) -> None:
        """Refill the clip pool with shuffled clips."""
        self._clip_pool = list(self.all_clips)
        random.shuffle(self._clip_pool)

    def _get_next_clip(self) -> Path:
        """Get the next clip from the pool, refilling if needed."""
        if not self._clip_pool:
            self._refill_pool()
        return self._clip_pool.pop()

    def _select_panels_to_swap(self, interval_index: int) -> List[int]:
        """
        Determine which panels to swap for this interval.

        Args:
            interval_index: Index of the current interval.

        Returns:
            List of panel indices to swap (0, 1, 2).
        """
        if self.swap_pattern == SwapPattern.ALL:
            return [0, 1, 2]

        elif self.swap_pattern == SwapPattern.SEQUENTIAL:
            # Cycle through panels
            panels = []
            for i in range(self.panels_to_swap):
                panels.append((self._swap_index + i) % 3)
            self._swap_index = (self._swap_index + self.panels_to_swap) % 3
            return panels

        elif self.swap_pattern == SwapPattern.ALTERNATING:
            # Alternate between swapping panels 0,2 and panel 1
            if interval_index % 2 == 0:
                return [0, 2][:self.panels_to_swap]
            else:
                return [1]

        else:  # RANDOM
            return random.sample([0, 1, 2], self.panels_to_swap)

    def build_timeline(
        self,
        beat_intervals: List[BeatInterval],
        audio_path: Optional[Path] = None,
    ) -> Timeline:
        """
        Build a timeline from beat intervals.

        Args:
            beat_intervals: List of BeatInterval objects from beat detection.
            audio_path: Optional path to the audio file.

        Returns:
            Timeline object with all segments.
        """
        if not beat_intervals:
            return Timeline(audio_path=audio_path)

        segments = []

        # Initialize current panels with random clips
        current_panels = [self._get_next_clip() for _ in range(3)]

        for i, interval in enumerate(beat_intervals):
            # Determine which panels to swap
            panels_to_swap = self._select_panels_to_swap(i)

            # Swap selected panels
            for panel in panels_to_swap:
                current_panels[panel] = self._get_next_clip()

            # Create clip assignments for this segment
            assignments = tuple(
                ClipAssignment(
                    panel=panel_idx,
                    clip_path=current_panels[panel_idx],
                    start_time=interval.start,
                    duration=interval.duration,
                )
                for panel_idx in range(3)
            )

            segments.append(
                TimelineSegment(
                    start_time=interval.start,
                    duration=interval.duration,
                    clips=assignments,
                )
            )

        # Calculate total duration
        total_duration = (
            beat_intervals[-1].end if beat_intervals else 0.0
        )

        return Timeline(
            segments=segments,
            audio_path=audio_path,
            total_duration=total_duration,
        )

    def build_from_audio(
        self,
        audio_path: Path,
        beats_per_clip: int = 4,
    ) -> Timeline:
        """
        Build a timeline directly from an audio file.

        Args:
            audio_path: Path to the audio file.
            beats_per_clip: Number of beats per clip transition.

        Returns:
            Timeline object.
        """
        from .beat_detector import BeatDetector

        detector = BeatDetector()
        beat_info = detector.detect_beats(audio_path)
        intervals = detector.get_beat_intervals(beat_info, beats_per_clip)

        return self.build_timeline(intervals, audio_path)


def create_timeline(
    clips: List[Path],
    audio_path: Path,
    beats_per_clip: int = 4,
    swap_pattern: SwapPattern = SwapPattern.RANDOM,
) -> Timeline:
    """
    Convenience function to create a timeline from clips and audio.

    Args:
        clips: List of clip file paths.
        audio_path: Path to the audio file.
        beats_per_clip: Number of beats per clip transition.
        swap_pattern: Pattern for swapping clips.

    Returns:
        Timeline object.
    """
    builder = TimelineBuilder(clips, swap_pattern)
    return builder.build_from_audio(audio_path, beats_per_clip)
