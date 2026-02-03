"""Automated ClipMash PMV generation."""

import requests
import time
import sys
from pathlib import Path
from typing import Optional
import json


class ClipMashAuto:
    """Automate ClipMash compilation creation."""

    def __init__(
        self,
        clipmash_url: str = "http://localhost:5174",
        stash_url: str = "http://localhost:9999",
        stash_api_key: str = "",
    ):
        self.clipmash_url = clipmash_url.rstrip("/")
        self.stash_url = stash_url.rstrip("/")
        self.stash_api_key = stash_api_key
        self.stash_headers = {
            "Content-Type": "application/json",
            "ApiKey": stash_api_key,
        }

    def check_health(self) -> bool:
        """Check if ClipMash is running."""
        try:
            r = requests.get(f"{self.clipmash_url}/api/system/health", timeout=5)
            return r.json().get("status") == "ok"
        except Exception:
            return False

    def upload_song(self, audio_path: str) -> dict:
        """Upload a song to ClipMash and get its ID and beats."""
        # Check if song already exists
        r = requests.get(f"{self.clipmash_url}/api/song")
        existing_songs = r.json() if r.status_code == 200 else []

        # Check by filename
        audio_filename = Path(audio_path).name
        for song in existing_songs:
            if audio_filename in song.get("fileName", ""):
                print(f"Song already uploaded with ID {song['songId']}")
                # Get beats
                r = requests.get(f"{self.clipmash_url}/api/song/{song['songId']}/beats")
                beats = r.json() if r.status_code == 200 else {"offsets": []}
                return {
                    "songId": song["songId"],
                    "duration": song.get("duration", 0),
                    "beats": beats,
                }

        # Upload new song
        print(f"Uploading song: {audio_filename}")
        with open(audio_path, "rb") as f:
            files = {"file": (audio_filename, f, "audio/mp4")}
            r = requests.post(
                f"{self.clipmash_url}/api/song/upload",
                files=files,
            )

        if r.status_code != 200:
            print(f"Failed to upload song: {r.text}")
            return None

        song_data = r.json()
        song_id = song_data.get("songId")

        # Get beats (may need to wait for beat detection)
        print("Detecting beats...")
        r = requests.get(f"{self.clipmash_url}/api/song/{song_id}/beats", timeout=120)
        beats = r.json() if r.status_code == 200 else {"offsets": []}

        print(f"Song ID: {song_id}, Duration: {song_data.get('duration', 0):.1f}s, Beats: {len(beats.get('offsets', []))}")

        return {
            "songId": song_id,
            "duration": song_data.get("duration", 0),
            "beats": beats,
        }

    def get_clipmash_markers_by_tag(self, tag_name: str, limit: int = 100, randomize: bool = True) -> list:
        """Get markers from ClipMash library filtered by tag/title.

        Args:
            tag_name: Tag to filter markers by
            limit: Maximum number of markers to return
            randomize: If True, randomize which videos/markers are selected
        """
        import random
        all_markers = []

        # Get all videos with their markers - only check videos that have markers
        r = requests.get(f"{self.clipmash_url}/api/library/video?pageSize=500", timeout=30)
        videos = r.json().get("content", [])

        # Only fetch details for videos that have markers
        videos_with_markers = [v for v in videos if v.get("markerCount", 0) > 0]

        # Randomize video order for variety between runs
        if randomize:
            random.shuffle(videos_with_markers)

        for v in videos_with_markers[:50]:  # Limit to 50 videos max for speed
            video_id = v["video"]["id"]
            # Get markers for this video
            try:
                r2 = requests.get(f"{self.clipmash_url}/api/library/video/{video_id}", timeout=10)
                video_data = r2.json()

                video_markers = []
                for marker in video_data.get("markers", []):
                    # Filter by tag name (primaryTag field)
                    if tag_name.lower() in marker.get("primaryTag", "").lower():
                        video_markers.append(marker)

                # Randomize markers within each video too
                if randomize and video_markers:
                    random.shuffle(video_markers)

                all_markers.extend(video_markers)
                if len(all_markers) >= limit:
                    return all_markers[:limit]
            except Exception:
                continue  # Skip videos that fail

        return all_markers

    def cleanup_clips_directory(self) -> int:
        """Clean up temporary clips directory to free disk space.

        Returns:
            Number of files deleted
        """
        import shutil
        clips_dir = Path(r"C:\Users\KittyTricks\AppData\Local\soundchaser128\stash-compilation-maker\cache\videos\clips")

        if not clips_dir.exists():
            return 0

        deleted = 0
        for f in clips_dir.glob("*.mp4"):
            try:
                f.unlink()
                deleted += 1
            except Exception:
                pass

        return deleted

    def list_marker_tags(self, min_count: int = 10) -> list:
        """List available marker tags from Stash."""
        query = """
        query {
            findTags(filter: {per_page: 500}) {
                tags { name scene_marker_count }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query},
        )
        data = r.json()
        tags = data["data"]["findTags"]["tags"]
        tags = [(t["name"], t["scene_marker_count"]) for t in tags if t["scene_marker_count"] >= min_count]
        tags.sort(key=lambda x: -x[1])
        return tags

    def get_markers_by_tag(self, tag_name: str, limit: int = 100) -> list:
        """Get scene markers filtered by primary tag name."""
        # First get the tag ID
        query = """
        query FindTag($name: String!) {
            findTags(tag_filter: { name: { value: $name, modifier: EQUALS } }) {
                tags { id name }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query, "variables": {"name": tag_name}},
        )
        data = r.json()
        tags = data["data"]["findTags"]["tags"]
        if not tags:
            print(f"Tag '{tag_name}' not found")
            return []

        tag_id = tags[0]["id"]

        # Now get markers with this primary tag
        query = """
        query FindMarkers($tagId: [ID!], $limit: Int!) {
            findSceneMarkers(
                scene_marker_filter: { tags: { value: $tagId, modifier: INCLUDES } }
                filter: { per_page: $limit, sort: "random" }
            ) {
                count
                scene_markers {
                    id
                    title
                    seconds
                    end_seconds
                    primary_tag { id name }
                    scene {
                        id
                        title
                        files { path duration }
                    }
                }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query, "variables": {"tagId": [tag_id], "limit": limit}},
        )
        data = r.json()
        return data["data"]["findSceneMarkers"]["scene_markers"]

    def import_videos_to_clipmash(self, markers: list) -> list:
        """Import videos from markers into ClipMash."""
        imported = []
        seen_scenes = set()

        # Get existing videos in ClipMash
        try:
            r = requests.get(f"{self.clipmash_url}/api/library/video?pageSize=1000")
            data = r.json()
            existing = {v.get("filePath", "").replace("\\", "/"): v["id"] for v in data.get("content", [])}
        except Exception:
            existing = {}

        for marker in markers:
            scene = marker["scene"]
            scene_id = scene["id"]

            if scene_id in seen_scenes:
                continue
            seen_scenes.add(scene_id)

            if not scene["files"]:
                continue

            file_path = scene["files"][0]["path"]
            file_path_normalized = file_path.replace("\\", "/")
            duration = scene["files"][0].get("duration", 0)

            # Add video to ClipMash library
            try:
                if file_path_normalized in existing:
                    video_id = existing[file_path_normalized]
                else:
                    # Add new video with required fields
                    r = requests.post(
                        f"{self.clipmash_url}/api/library/video",
                        json={
                            "path": file_path_normalized,
                            "type": "local",
                            "recurse": False,
                        },
                    )
                    if r.status_code == 200:
                        result = r.json()
                        if isinstance(result, list) and len(result) > 0:
                            video_id = result[0].get("id")
                            # Add to existing cache
                            existing[file_path_normalized] = video_id
                        else:
                            continue
                    else:
                        continue

                imported.append({
                    "video_id": video_id,
                    "scene_id": scene_id,
                    "path": file_path,
                    "marker": marker,
                })
            except Exception as e:
                print(f"Error importing {file_path}: {e}")
                continue

        return imported

    def create_markers_in_clipmash(self, imported_videos: list) -> list:
        """Create markers in ClipMash from Stash markers."""
        created_markers = []

        for idx, item in enumerate(imported_videos):
            marker = item["marker"]
            video_id = item["video_id"]

            start = marker["seconds"]
            end = marker.get("end_seconds") or (start + 10)  # Default 10 sec
            title = marker.get("title", marker["primary_tag"]["name"])

            try:
                r = requests.post(
                    f"{self.clipmash_url}/api/library/marker",
                    json={
                        "videoId": video_id,
                        "marker": {
                            "videoId": video_id,
                            "start": start,
                            "end": end,
                            "title": title,
                            "indexWithinVideo": idx,
                            "videoInteractive": False,
                        },
                        "createInStash": False,
                    },
                )
                if r.status_code == 200:
                    created_markers.append(r.json())
            except Exception as e:
                print(f"Error creating marker: {e}")
                continue

        return created_markers

    def create_compilation(
        self,
        marker_tag: str,
        audio_path: str,
        output_name: str = "compilation",
        clip_count: int = 50,
        min_clip_duration: float = 2.0,
        max_clip_duration: float = 6.0,
    ) -> Optional[str]:
        """
        Create a full compilation from tag and audio.

        Args:
            marker_tag: Name of the marker tag to filter by (e.g., "Blowjob_AI")
            audio_path: Path to the audio file
            output_name: Name for the output video
            clip_count: Number of clips to include
            min_clip_duration: Minimum clip duration in seconds
            max_clip_duration: Maximum clip duration in seconds

        Returns:
            Path to the generated video, or None if failed.
        """
        print(f"\n=== Creating PMV Compilation ===")
        print(f"Tag: {marker_tag}")
        print(f"Audio: {audio_path}")
        print(f"Clips: {clip_count}")

        # Step 1: Always get fresh random markers from Stash (100k+ markers available)
        print(f"\n[1/5] Fetching random markers from Stash...")
        stash_markers = self.get_markers_by_tag(marker_tag, limit=clip_count * 3)
        if not stash_markers:
            print("No markers found in Stash!")
            return None
        print(f"Found {len(stash_markers)} random markers from Stash")

        # Import videos to ClipMash (will skip already-imported ones)
        print(f"Importing videos to ClipMash...")
        imported = self.import_videos_to_clipmash(stash_markers[:clip_count])
        print(f"Imported {len(imported)} videos")

        # Create markers in ClipMash
        print(f"Creating markers in ClipMash...")
        cm_markers = self.create_markers_in_clipmash(imported)
        print(f"Created {len(cm_markers)} markers")

        if not cm_markers:
            print("No markers available!")
            return None

        print(f"Using {len(cm_markers)} markers for compilation")

        # Step 2: Upload song and get beats
        print(f"\n[2/5] Uploading song and detecting beats...")
        song_data = self.upload_song(audio_path)
        if not song_data:
            print("Failed to upload song!")
            return None

        song_id = song_data["songId"]
        beats = song_data["beats"]
        beat_offsets = beats.get("offsets", [])
        print(f"Got {len(beat_offsets)} beats")

        # Step 3: Get a new project ID
        print(f"\n[3/5] Creating project...")
        r = requests.get(f"{self.clipmash_url}/api/project/id")
        project_id = r.json().get("id", r.json()) if isinstance(r.json(), dict) else r.json()

        # Step 4: Create the compilation
        print(f"\n[4/5] Generating compilation (this may take a while)...")

        # Build proper SelectedMarker objects as required by ClipMash API
        # Select markers ensuring maximum video diversity (no same-video back-to-back)
        import random

        def select_diverse_markers(markers, count):
            """Select markers ensuring no two consecutive clips are from the same video."""
            if len(markers) <= 1:
                return markers[:count]

            # Group markers by video
            by_video = {}
            for m in markers:
                vid = m["videoId"]
                if vid not in by_video:
                    by_video[vid] = []
                by_video[vid].append(m)

            # Shuffle each video's markers
            for vid in by_video:
                random.shuffle(by_video[vid])

            # Interleave markers from different videos
            result = []
            video_ids = list(by_video.keys())
            random.shuffle(video_ids)

            last_video = None
            attempts = 0
            max_attempts = count * 10

            while len(result) < count and attempts < max_attempts:
                attempts += 1

                # Find a video different from the last one
                available = [v for v in video_ids if v != last_video and by_video[v]]
                if not available:
                    # If no different video available, use any with markers
                    available = [v for v in video_ids if by_video[v]]

                if not available:
                    break  # No more markers

                # Pick a random available video
                vid = random.choice(available)
                marker = by_video[vid].pop(0)
                result.append(marker)
                last_video = vid

                # Remove empty videos from rotation
                if not by_video[vid]:
                    video_ids.remove(vid)

            return result

        selected_marker_list = select_diverse_markers(cm_markers, clip_count)
        print(f"Selected {len(selected_marker_list)} diverse markers from {len(set(m['videoId'] for m in selected_marker_list))} different videos")

        selected_markers = []
        for idx, m in enumerate(selected_marker_list):
            # ClipMash marker fields: id, videoId, primaryTag, start, end, source, indexWithinVideo
            start = m.get("start", 0)
            end = m.get("end", start + 10)

            # Each marker needs full SelectedMarker structure
            selected_marker = {
                "id": m["id"],
                "videoId": m["videoId"],
                "title": m.get("primaryTag", ""),
                "indexWithinVideo": m.get("indexWithinVideo", idx),
                "loops": 1,
                "selected": True,
                "selectedRange": [start, end],
                "source": m.get("source", "Folder"),  # Use actual source from marker
            }
            selected_markers.append(selected_marker)

        # Get clips for the project with proper ClipOptions structure
        # clipPicker types: roundRobin, weightedRandom, equalLength, noSplit
        # order types: random, scene, no-op, fixed

        # Get song duration - this is the MAX length for our video
        song_duration = song_data.get("duration", 143)

        # Calculate target clip duration (aim for 2-4 second clips for PMV style)
        target_clip_duration = max(min_clip_duration, min(max_clip_duration, 3.0))
        spread = 1.0  # +/- 1 second variation

        print(f"Song duration: {song_duration:.1f}s, Target clip: {target_clip_duration:.1f}s (+/- {spread:.1f}s)")

        # Use roundRobin with length parameter to constrain total video duration
        clips_payload = {
            "markers": selected_markers,
            "seed": str(int(time.time())),
            "clips": {
                "clipPicker": {
                    "type": "roundRobin",
                    "length": int(song_duration),  # Total video length = song length
                    "lenientDuration": True,
                    "minClipDuration": min_clip_duration,
                    "clipLengths": {
                        "type": "randomized",
                        "baseDuration": target_clip_duration,
                        "divisor": 1,
                        "spread": spread,  # Variation in clip duration
                    },
                },
                "order": {"type": "no-op"},  # Preserve our diverse marker order
            },
        }

        r = requests.post(
            f"{self.clipmash_url}/api/project/clips",
            json=clips_payload,
        )

        if r.status_code != 200:
            print(f"Error getting clips: {r.text}")
            return None

        clips_data = r.json()

        # Use the song_id from upload step
        song_ids = [song_id] if song_id else []

        # outputResolution is a tuple [width, height], not an object
        # Ensure filename has .mp4 extension for FFmpeg
        if not output_name.endswith(".mp4"):
            output_name = f"{output_name}.mp4"

        create_payload = {
            "videoId": project_id,
            "clips": clips_data.get("clips", []),
            "selectedMarkers": selected_markers,
            "songIds": song_ids,
            "fileName": output_name,
            "outputFps": 30,
            "outputResolution": [1920, 1080],
            "musicVolume": 1.0,
            "videoCodec": "h264",
            "videoQuality": "medium",
            "encodingEffort": "medium",
            "forceReEncode": False,
            "includeOriginalFileName": False,
        }

        r = requests.post(
            f"{self.clipmash_url}/api/project/create",
            json=create_payload,
        )

        if r.status_code != 200:
            print(f"Error creating project: {r.text}")
            return None

        # Step 5: Wait for completion
        print(f"\n[5/5] Waiting for render to complete...")

        while True:
            r = requests.get(f"{self.clipmash_url}/api/project/finished")
            finished = r.json() if r.text else []

            # Check for our project - finished is a list of filenames
            for item in finished:
                # Item can be a string (filename) or dict
                if isinstance(item, str):
                    if output_name in item:
                        output_dir = r"C:\Users\KittyTricks\AppData\Local\soundchaser128\stash-compilation-maker\cache\videos\finished"
                        output_path = f"{output_dir}\\{item}"
                        print(f"\n=== Done! ===")
                        print(f"Output: {output_path}")
                        # Cleanup temporary clips
                        deleted = self.cleanup_clips_directory()
                        if deleted > 0:
                            print(f"Cleaned up {deleted} temporary clips")
                        return output_path
                elif isinstance(item, dict):
                    if item.get("id") == project_id or output_name in item.get("fileName", ""):
                        output_path = item.get("path", item.get("fileName"))
                        print(f"\n=== Done! ===")
                        print(f"Output: {output_path}")
                        # Cleanup temporary clips
                        deleted = self.cleanup_clips_directory()
                        if deleted > 0:
                            print(f"Cleaned up {deleted} temporary clips")
                        return output_path

            # Check progress
            try:
                r = requests.get(f"{self.clipmash_url}/api/progress")
                if r.text:
                    progress = r.json()
                    if progress:
                        for p in progress:
                            if p.get("itemsFinished") and p.get("itemsTotal"):
                                pct = (p["itemsFinished"] / p["itemsTotal"]) * 100
                                print(f"  Progress: {pct:.0f}% ({p['itemsFinished']}/{p['itemsTotal']})", end="\r")
            except Exception:
                pass  # Progress endpoint may return empty response

            time.sleep(2)


def main():
    """CLI entry point."""
    import argparse
    from dotenv import load_dotenv
    import os

    # Load config
    load_dotenv(Path(".env"))

    parser = argparse.ArgumentParser(description="Automated PMV creation with ClipMash")
    parser.add_argument("--tag", "-t", required=False, help="Marker tag to filter by (e.g., Blowjob_AI)")
    parser.add_argument("--audio", "-a", required=False, help="Path to audio file")
    parser.add_argument("--output", "-o", default="pmv_compilation", help="Output filename (without extension)")
    parser.add_argument("--clips", "-n", type=int, default=50, help="Number of marker sources to use (default: 50)")
    parser.add_argument("--seed", "-s", type=int, help="Random seed for reproducible marker selection")
    parser.add_argument("--list-tags", action="store_true", help="List available marker tags and exit")
    parser.add_argument("--cleanup", action="store_true", help="Clean up temporary clips directory and exit")

    args = parser.parse_args()

    auto = ClipMashAuto(
        stash_api_key=os.getenv("STASH_API_KEY", ""),
    )

    if not auto.check_health():
        print("Error: ClipMash is not running at http://localhost:5174")
        print("Start it with: ClipMash before running this script.")
        sys.exit(1)

    if args.cleanup:
        deleted = auto.cleanup_clips_directory()
        print(f"Cleaned up {deleted} temporary clips")
        sys.exit(0)

    if args.list_tags:
        print("\nAvailable marker tags (with counts):\n")
        tags = auto.list_marker_tags(min_count=10)
        for name, count in tags:
            print(f"  {name}: {count}")
        sys.exit(0)

    # Validate required args for compilation
    if not args.tag or not args.audio:
        parser.error("--tag and --audio are required for compilation")

    # Set random seed if provided (for reproducible runs)
    if args.seed is not None:
        import random
        random.seed(args.seed)
        print(f"Using random seed: {args.seed}")

    # Run the compilation
    result = auto.create_compilation(
        marker_tag=args.tag,
        audio_path=args.audio,
        output_name=args.output,
        clip_count=args.clips,
    )

    if result:
        print(f"\nSuccess! Video saved to: {result}")
    else:
        print("\nFailed to create compilation")
        sys.exit(1)


if __name__ == "__main__":
    main()
