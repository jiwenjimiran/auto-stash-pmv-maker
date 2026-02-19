"""Automated ClipMash PMV generation."""

import requests
import time
import sys
from pathlib import Path
from typing import List, Optional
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

    def ensure_stash_config(self) -> bool:
        """Ensure ClipMash has Stash credentials configured for stash imports.

        ClipMash stores config in-memory per session, so we push our Stash
        URL and API key each time to guarantee the stash import works.
        """
        if not self.stash_api_key:
            return False
        try:
            r = requests.post(
                f"{self.clipmash_url}/api/system/configuration",
                json={
                    "stash": {
                        "stashUrl": self.stash_url,
                        "apiKey": self.stash_api_key,
                    },
                },
                timeout=10,
            )
            return r.status_code == 200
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

    # ClipMash cache is mounted at /clipmash-data in the pmv-creator container
    CLIPMASH_CACHE = Path("/clipmash-data/cache")

    def cleanup_clips_directory(self) -> int:
        """Clean up temporary clips directory from shared ClipMash cache.

        Returns:
            Number of files deleted
        """
        clips_dir = self.CLIPMASH_CACHE / "videos" / "clips"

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

    def cleanup_finished_video(self, filename: str) -> bool:
        """Delete a finished video from ClipMash cache after copying.

        Args:
            filename: Name of the video file to delete

        Returns:
            True if deleted successfully
        """
        finished_path = self.CLIPMASH_CACHE / "videos" / "finished" / filename

        try:
            if finished_path.exists():
                finished_path.unlink()
                return True
        except Exception:
            pass
        return False

    def cleanup_old_music(self, keep_recent: int = 5) -> int:
        """Clean up old uploaded music files, keeping the most recent ones.

        Args:
            keep_recent: Number of recent music folders to keep

        Returns:
            Number of folders deleted
        """
        import shutil

        music_dir = self.CLIPMASH_CACHE / "music"

        if not music_dir.exists():
            return 0

        try:
            # Get directories sorted by modification time (newest first)
            dirs = sorted(
                [d for d in music_dir.iterdir() if d.is_dir()],
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )

            # Delete old ones (keep most recent)
            deleted = 0
            for old_dir in dirs[keep_recent:]:
                try:
                    shutil.rmtree(old_dir)
                    deleted += 1
                except Exception:
                    pass

            return deleted
        except Exception:
            return 0

    def get_finished_video_path(self, filename: str) -> Optional[Path]:
        """Get the path to a finished video in the shared cache.

        Args:
            filename: Name of the video file

        Returns:
            Path to the video file, or None if not found
        """
        video_path = self.CLIPMASH_CACHE / "videos" / "finished" / filename
        if video_path.exists():
            return video_path
        return None

    def find_performer_id(self, name: str) -> Optional[str]:
        """Look up a performer ID by name."""
        query = """
        query FindPerformer($name: String!) {
            findPerformers(performer_filter: { name: { value: $name, modifier: EQUALS } }) {
                performers { id name }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query, "variables": {"name": name}},
        )
        data = r.json()
        performers = data.get("data", {}).get("findPerformers", {}).get("performers", [])
        if performers:
            return performers[0]["id"]
        # Try partial match if exact match fails
        query = """
        query FindPerformer($name: String!) {
            findPerformers(performer_filter: { name: { value: $name, modifier: INCLUDES } }, filter: { per_page: 5 }) {
                performers { id name }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query, "variables": {"name": name}},
        )
        data = r.json()
        performers = data.get("data", {}).get("findPerformers", {}).get("performers", [])
        if performers:
            print(f"No exact match for '{name}', using partial match: {performers[0]['name']}")
            return performers[0]["id"]
        return None

    def find_studio_id(self, name: str) -> Optional[str]:
        """Look up a studio ID by name."""
        query = """
        query FindStudio($name: String!) {
            findStudios(studio_filter: { name: { value: $name, modifier: EQUALS } }) {
                studios { id name }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query, "variables": {"name": name}},
        )
        data = r.json()
        studios = data.get("data", {}).get("findStudios", {}).get("studios", [])
        if studios:
            return studios[0]["id"]
        # Try partial match
        query = """
        query FindStudio($name: String!) {
            findStudios(studio_filter: { name: { value: $name, modifier: INCLUDES } }, filter: { per_page: 5 }) {
                studios { id name }
            }
        }
        """
        r = requests.post(
            f"{self.stash_url}/graphql",
            headers=self.stash_headers,
            json={"query": query, "variables": {"name": name}},
        )
        data = r.json()
        studios = data.get("data", {}).get("findStudios", {}).get("studios", [])
        if studios:
            print(f"No exact match for '{name}', using partial match: {studios[0]['name']}")
            return studios[0]["id"]
        return None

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

    def get_markers_by_filter(
        self,
        performer: Optional[str] = None,
        studio: Optional[str] = None,
        limit: int = 100,
    ) -> list:
        """Get scene markers from scenes matching performer and/or studio filters.

        Uses Stash's SceneFilterType for precise filtering by performer ID or
        studio ID. This is more accurate than free-text search.

        Args:
            performer: Performer name to filter by.
            studio: Studio name to filter by.
            limit: Maximum number of markers to return.

        Returns:
            List of scene markers. Only scenes with markers are included.
        """
        import random as _random

        # Resolve names to IDs
        performer_id = None
        studio_id = None

        if performer:
            performer_id = self.find_performer_id(performer)
            if not performer_id:
                print(f"Performer '{performer}' not found in Stash")
                return []
            print(f"Found performer: {performer} (ID: {performer_id})")

        if studio:
            studio_id = self.find_studio_id(studio)
            if not studio_id:
                print(f"Studio '{studio}' not found in Stash")
                return []
            print(f"Found studio: {studio} (ID: {studio_id})")

        if not performer_id and not studio_id:
            print("No performer or studio specified")
            return []

        query = """
        query FindScenes($filter: FindFilterType, $sceneFilter: SceneFilterType) {
            findScenes(filter: $filter, scene_filter: $sceneFilter) {
                count
                scenes {
                    id
                    title
                    scene_markers {
                        id
                        title
                        seconds
                        end_seconds
                        primary_tag { id name }
                    }
                    files { path duration }
                }
            }
        }
        """

        all_markers = []
        page = 1
        per_page = 100
        total_scenes = 0
        scenes_with_markers = 0
        total_result_count = None

        # Build scene filter
        scene_filter = {}
        if performer_id:
            scene_filter["performers"] = {
                "value": [performer_id],
                "modifier": "INCLUDES",
            }
        if studio_id:
            scene_filter["studios"] = {
                "value": [studio_id],
                "modifier": "INCLUDES",
            }

        while True:
            r = requests.post(
                f"{self.stash_url}/graphql",
                headers=self.stash_headers,
                json={
                    "query": query,
                    "variables": {
                        "filter": {
                            "per_page": per_page,
                            "page": page,
                            "sort": "updated_at",
                            "direction": "DESC",
                        },
                        "sceneFilter": scene_filter,
                    },
                },
            )
            data = r.json()
            find_result = data.get("data", {}).get("findScenes", {})
            scenes = find_result.get("scenes", [])

            if total_result_count is None:
                total_result_count = find_result.get("count", 0)

            if not scenes:
                break

            total_scenes += len(scenes)

            for scene in scenes:
                scene_files = scene.get("files", [])
                if not scene_files:
                    continue

                scene_markers = scene.get("scene_markers", [])
                if not scene_markers:
                    continue

                scenes_with_markers += 1

                for marker in scene_markers:
                    all_markers.append({
                        "id": marker["id"],
                        "title": marker.get("title", ""),
                        "seconds": marker["seconds"],
                        "end_seconds": marker.get("end_seconds"),
                        "primary_tag": marker.get("primary_tag", {"id": "", "name": ""}),
                        "scene": {
                            "id": scene["id"],
                            "title": scene.get("title", ""),
                            "files": scene_files,
                        },
                    })

            if len(scenes) < per_page or total_scenes >= (total_result_count or 0):
                break

            page += 1

        filter_desc = []
        if performer:
            filter_desc.append(f"performer '{performer}'")
        if studio:
            filter_desc.append(f"studio '{studio}'")

        if total_scenes == 0:
            print(f"No scenes found for {' and '.join(filter_desc)}")
        else:
            print(f"Found {total_scenes} scenes for {' and '.join(filter_desc)}, "
                  f"{scenes_with_markers} have markers ({len(all_markers)} total markers)")

        _random.shuffle(all_markers)
        return all_markers[:limit]

    def get_markers_by_search(self, search_query: str, limit: int = 100) -> list:
        """Get scene markers from scenes matching a free-text search query.

        Uses Stash's FindFilterType.q which searches across scene titles,
        performer names, studio names, codes, and other indexed fields.

        Only scenes that have markers are useful -- scenes without markers are
        skipped because markers define the actual clip-worthy segments.

        The method paginates through ALL search results (using a stable sort
        order) to find every scene with markers, then shuffles the collected
        markers and returns up to ``limit``.

        Args:
            search_query: Free-text search (e.g., performer name, studio, title).
            limit: Maximum number of markers to return.

        Returns:
            List of scene markers in the same format as get_markers_by_tag().
            Only returns markers from scenes that actually have them.
        """
        import random as _random

        query = """
        query FindScenes($filter: FindFilterType) {
            findScenes(filter: $filter) {
                count
                scenes {
                    id
                    title
                    scene_markers {
                        id
                        title
                        seconds
                        end_seconds
                        primary_tag { id name }
                    }
                    files { path duration }
                }
            }
        }
        """

        all_markers = []
        page = 1
        per_page = 100
        total_scenes = 0
        scenes_with_markers = 0
        total_result_count = None

        # Paginate through ALL search results so we don't miss scenes with
        # markers.  We use a stable sort (updated_at) instead of "random"
        # because random re-shuffles on every page request, causing pages to
        # overlap and miss results.
        while True:
            r = requests.post(
                f"{self.stash_url}/graphql",
                headers=self.stash_headers,
                json={
                    "query": query,
                    "variables": {
                        "filter": {
                            "q": search_query,
                            "per_page": per_page,
                            "page": page,
                            "sort": "updated_at",
                            "direction": "DESC",
                        }
                    },
                },
            )
            data = r.json()
            find_result = data.get("data", {}).get("findScenes", {})
            scenes = find_result.get("scenes", [])

            if total_result_count is None:
                total_result_count = find_result.get("count", 0)

            if not scenes:
                break

            total_scenes += len(scenes)

            for scene in scenes:
                scene_files = scene.get("files", [])
                if not scene_files:
                    continue

                scene_markers = scene.get("scene_markers", [])
                if not scene_markers:
                    continue  # Skip scenes without markers

                scenes_with_markers += 1

                for marker in scene_markers:
                    all_markers.append({
                        "id": marker["id"],
                        "title": marker.get("title", ""),
                        "seconds": marker["seconds"],
                        "end_seconds": marker.get("end_seconds"),
                        "primary_tag": marker.get("primary_tag", {"id": "", "name": ""}),
                        "scene": {
                            "id": scene["id"],
                            "title": scene.get("title", ""),
                            "files": scene_files,
                        },
                    })

            # Stop if we've fetched all pages
            if len(scenes) < per_page or total_scenes >= (total_result_count or 0):
                break

            page += 1

        if total_scenes == 0:
            print(f"No scenes found matching '{search_query}'")
        else:
            print(f"Found {total_scenes} scenes matching '{search_query}', "
                  f"{scenes_with_markers} have markers ({len(all_markers)} total markers)")

        # Shuffle so we get variety across runs, then trim to limit
        _random.shuffle(all_markers)
        return all_markers[:limit]

    def import_videos_to_clipmash(self, markers: list) -> list:
        """Import videos from Stash markers into ClipMash.

        Uses ClipMash's ``type: "stash"`` import (passing Stash scene IDs)
        so that ClipMash pulls scenes directly from Stash.  Falls back to
        matching already-imported videos by file path.
        """
        imported = []
        seen_scenes = set()

        # Build lookup of existing ClipMash library videos by file path and stash scene ID
        existing_by_path = {}
        existing_by_stash_id = {}
        try:
            r = requests.get(f"{self.clipmash_url}/api/library/video?pageSize=5000")
            data = r.json()
            for item in data.get("content", []):
                # ClipMash returns {video: {...}, markerCount: N} structure
                v = item.get("video", {}) if isinstance(item, dict) and "video" in item else item
                vid_id = v.get("id")
                if not vid_id:
                    continue
                fp = (v.get("filePath") or "").replace("\\", "/")
                if fp:
                    existing_by_path[fp] = vid_id
                stash_id = v.get("stashSceneId")
                if stash_id is not None:
                    existing_by_stash_id[str(stash_id)] = vid_id
            print(f"  Found {len(existing_by_stash_id)} existing videos in ClipMash library")
        except Exception as e:
            print(f"  Warning: Could not load existing videos: {e}")

        # Collect unique Stash scene IDs that are NOT already in ClipMash
        scene_ids_to_import = []
        markers_by_scene = {}  # scene_id -> list of markers

        for marker in markers:
            scene = marker["scene"]
            scene_id = scene["id"]

            if scene_id not in markers_by_scene:
                markers_by_scene[scene_id] = []
            markers_by_scene[scene_id].append(marker)

            if scene_id in seen_scenes:
                continue
            seen_scenes.add(scene_id)

            if not scene.get("files"):
                continue

            file_path = scene["files"][0]["path"].replace("\\", "/")
            # Convert Windows path to Linux path for matching
            linux_file_path = file_path
            if linux_file_path.startswith("Z:/") or linux_file_path.startswith("z:/"):
                linux_file_path = "/mnt/z/" + linux_file_path[3:]

            # Check if already in ClipMash (by stash scene ID or file path)
            video_id = existing_by_stash_id.get(str(scene_id)) or existing_by_path.get(linux_file_path)
            if video_id:
                for m in markers_by_scene[scene_id]:
                    imported.append({
                        "video_id": video_id,
                        "scene_id": scene_id,
                        "path": scene["files"][0]["path"],
                        "marker": m,
                    })
            else:
                scene_ids_to_import.append(scene_id)

        # Import videos - use local file paths for .mp4 files (faster),
        # but fall back to Stash import for other formats like .mkv
        # (ClipMash local import only supports .mp4)
        if scene_ids_to_import:
            # Build scene_id -> file_path mapping and separate by extension
            mp4_scenes = {}  # Can use local import
            other_scenes = []  # Must use Stash import

            for scene_id in scene_ids_to_import:
                if scene_id in markers_by_scene:
                    marker = markers_by_scene[scene_id][0]
                    scene = marker["scene"]
                    if scene.get("files"):
                        file_path = scene["files"][0]["path"].replace("\\", "/")
                        if file_path.lower().endswith(".mp4"):
                            mp4_scenes[scene_id] = file_path
                        else:
                            other_scenes.append(scene_id)

            # For non-mp4 files, use Stash import directly (more reliable)
            if other_scenes:
                print(f"  Importing {len(other_scenes)} non-mp4 videos via Stash...")
                self.ensure_stash_config()
                self._stash_import_fallback(
                    other_scenes, markers_by_scene,
                    existing_by_path, existing_by_stash_id, imported,
                )

            # For mp4 files, try local import (faster)
            if not mp4_scenes:
                # No mp4 files to import locally
                return imported

            # Group mp4 scenes by parent directory to minimize API calls
            dirs_to_scenes = {}
            for scene_id, file_path in mp4_scenes.items():
                parent_dir = str(Path(file_path).parent).replace("\\", "/")
                # Convert Windows path (Z:/) to Linux path (/mnt/z/) for ClipMash container
                if parent_dir.startswith("Z:/"):
                    parent_dir = "/mnt/z/" + parent_dir[3:]
                elif parent_dir.startswith("z:/"):
                    parent_dir = "/mnt/z/" + parent_dir[3:]
                # Also convert the file_path for matching later
                linux_file_path = file_path
                if linux_file_path.startswith("Z:/") or linux_file_path.startswith("z:/"):
                    linux_file_path = "/mnt/z/" + linux_file_path[3:]
                if parent_dir not in dirs_to_scenes:
                    dirs_to_scenes[parent_dir] = []
                dirs_to_scenes[parent_dir].append((scene_id, linux_file_path))

            TIMEOUT_PER_DIR = 60  # Local ffprobe is much faster
            MAX_RETRIES = 2
            total_imported = 0
            total_dirs = len(dirs_to_scenes)
            failed_scene_ids = []

            print(f"  Importing {len(mp4_scenes)} mp4 videos from {total_dirs} directories...")

            for dir_num, (parent_dir, scenes_in_dir) in enumerate(dirs_to_scenes.items(), 1):
                # Retry logic with backoff
                success = False
                for retry in range(MAX_RETRIES + 1):
                    if retry > 0:
                        wait_time = 3 * retry
                        print(f"  Retry {retry}/{MAX_RETRIES} after {wait_time}s...", end="", flush=True)
                        time.sleep(wait_time)

                    print(f"  Dir {dir_num}/{total_dirs}: {parent_dir} ({len(scenes_in_dir)} videos)...", end="", flush=True)

                    try:
                        r = requests.post(
                            f"{self.clipmash_url}/api/library/video",
                            json={
                                "type": "local",
                                "path": parent_dir,
                                "recurse": False,
                            },
                            timeout=TIMEOUT_PER_DIR * len(scenes_in_dir),
                        )
                        if r.status_code == 200:
                            result = r.json()
                            if isinstance(result, list):
                                print(f" imported {len(result)} files...", end="", flush=True)

                                # Build path -> video_id lookup from results
                                for v in result:
                                    vid_id = v.get("id")
                                    fp = (v.get("filePath") or "").replace("\\", "/")
                                    if vid_id and fp:
                                        existing_by_path[fp] = vid_id

                                # Match imported videos to our scenes
                                matched_count = 0
                                for scene_id, file_path in scenes_in_dir:
                                    video_id = existing_by_path.get(file_path)
                                    if video_id and scene_id in markers_by_scene:
                                        for m in markers_by_scene[scene_id]:
                                            imported.append({
                                                "video_id": video_id,
                                                "scene_id": scene_id,
                                                "path": file_path,
                                                "marker": m,
                                            })
                                        matched_count += 1
                                    elif not video_id:
                                        # Debug: file not found in import results
                                        print(f"\n    WARNING: File not in results: {file_path}", flush=True)

                                total_imported += matched_count
                                print(f" OK ({matched_count} matched)")
                                success = True
                                break  # Success, exit retry loop
                            else:
                                print(f" unexpected response")
                        elif r.status_code == 500:
                            print(f" HTTP 500")
                            # Continue to retry
                        else:
                            print(f" HTTP {r.status_code}")
                            break  # Non-retryable
                    except requests.exceptions.Timeout:
                        print(f" timeout")
                        # Continue to retry
                    except Exception as e:
                        print(f" error: {e}")
                        # Continue to retry

                if not success:
                    failed_scene_ids.extend([sid for sid, _ in scenes_in_dir])

            if total_imported > 0:
                print(f"Imported {total_imported} videos via local file access")

            # If some scenes failed, try stash import as fallback
            if failed_scene_ids:
                print(f"  Falling back to Stash import for {len(failed_scene_ids)} failed scenes...")
                self.ensure_stash_config()
                self._stash_import_fallback(
                    failed_scene_ids, markers_by_scene,
                    existing_by_path, existing_by_stash_id, imported,
                )

        return imported

    def _stash_import_fallback(
        self, scene_ids, markers_by_scene,
        existing_by_path, existing_by_stash_id, imported,
    ):
        """Fallback: import videos via Stash HTTP streaming (slower but more reliable)."""
        BATCH_SIZE = 3
        TIMEOUT_PER_SCENE = 120

        for batch_start in range(0, len(scene_ids), BATCH_SIZE):
            batch = scene_ids[batch_start:batch_start + BATCH_SIZE]
            batch_num = batch_start // BATCH_SIZE + 1
            total_batches = (len(scene_ids) + BATCH_SIZE - 1) // BATCH_SIZE

            print(f"  Stash fallback {batch_num}/{total_batches}...", end="", flush=True)

            try:
                r = requests.post(
                    f"{self.clipmash_url}/api/library/video",
                    json={
                        "type": "stash",
                        "sceneIds": [int(sid) for sid in batch],
                    },
                    timeout=TIMEOUT_PER_SCENE * len(batch),
                )
                if r.status_code == 200:
                    result = r.json()
                    if isinstance(result, list):
                        for v in result:
                            vid_id = v.get("id")
                            stash_id = v.get("stashSceneId")
                            fp = (v.get("filePath") or "").replace("\\", "/")

                            if not vid_id:
                                continue

                            if fp:
                                existing_by_path[fp] = vid_id
                            if stash_id is not None:
                                existing_by_stash_id[str(stash_id)] = vid_id

                            matched_scene_id = str(stash_id) if stash_id is not None else None
                            if matched_scene_id and matched_scene_id in markers_by_scene:
                                for m in markers_by_scene[matched_scene_id]:
                                    imported.append({
                                        "video_id": vid_id,
                                        "scene_id": matched_scene_id,
                                        "path": fp or m["scene"]["files"][0]["path"],
                                        "marker": m,
                                    })
                        print(f" OK ({len(result)} videos)")
                    else:
                        print(f" unexpected response")
                else:
                    print(f" HTTP {r.status_code}")
            except Exception as e:
                print(f" error: {e}")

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
        marker_tags: Optional[List[str]] = None,
        audio_path: str = "",
        output_name: str = "compilation",
        clip_count: int = 50,
        min_clip_duration: float = 2.0,
        max_clip_duration: float = 6.0,
        search_query: Optional[str] = None,
        performer: Optional[str] = None,
        studio: Optional[str] = None,
        progress_callback: Optional[callable] = None,
    ) -> Optional[dict]:
        """
        Create a full compilation from tag(s)/search/performer/studio and audio.

        Args:
            marker_tags: List of marker tag names to filter by (e.g., ["Blowjob_AI", "Cumshot"]).
                        Optional. Multiple tags are OR'd together.
            audio_path: Path to the audio file
            output_name: Name for the output video
            clip_count: Number of clips to include
            min_clip_duration: Minimum clip duration in seconds
            max_clip_duration: Maximum clip duration in seconds
            search_query: Free-text search query (less precise, searches all fields).
            performer: Performer name to filter by (precise filter by performer ID).
            studio: Studio name to filter by (precise filter by studio ID).

        Returns:
            Path to the generated video, or None if failed.
        """
        if not marker_tags and not search_query and not performer and not studio:
            print("Error: At least one of --tag, --search, --performer, or --studio must be provided")
            return None

        print(f"\n=== Creating PMV Compilation ===")
        if performer:
            print(f"Performer: {performer}")
        if studio:
            print(f"Studio: {studio}")
        if search_query:
            print(f"Search: {search_query}")
        if marker_tags:
            print(f"Tags: {', '.join(marker_tags)}")
        print(f"Audio: {audio_path}")
        print(f"Clips: {clip_count}")

        # Step 1: Get markers from Stash
        print(f"\n[1/5] Fetching markers from Stash...")
        if progress_callback:
            progress_callback("fetching_markers", 15, "Fetching markers from Stash...")

        # Fetch more markers than needed to account for import failures
        # We'll request 5x the clip count to ensure we have enough after failures
        fetch_multiplier = 5
        stash_markers = []

        # Use performer/studio filter if specified (most precise)
        if performer or studio:
            stash_markers = self.get_markers_by_filter(
                performer=performer,
                studio=studio,
                limit=clip_count * fetch_multiplier,
            )
            # Apply tag filter if also specified
            if stash_markers and marker_tags:
                tags_lower = [t.lower() for t in marker_tags]
                stash_markers = [
                    m for m in stash_markers
                    if any(
                        t in m.get("primary_tag", {}).get("name", "").lower()
                        for t in tags_lower
                    )
                ]
                print(f"Filtered to {len(stash_markers)} markers matching tags: {', '.join(marker_tags)}")
        elif search_query and marker_tags:
            # Both search and tags: search for scenes, then filter markers by tag(s)
            stash_markers = self.get_markers_by_search(search_query, limit=clip_count * fetch_multiplier)
            if stash_markers:
                tags_lower = [t.lower() for t in marker_tags]
                stash_markers = [
                    m for m in stash_markers
                    if any(
                        t in m.get("primary_tag", {}).get("name", "").lower()
                        for t in tags_lower
                    )
                ]
                print(f"Filtered to {len(stash_markers)} markers matching tags: {', '.join(marker_tags)}")
        elif search_query:
            # Search only: get all markers from matching scenes
            stash_markers = self.get_markers_by_search(search_query, limit=clip_count * fetch_multiplier)
        elif marker_tags and len(marker_tags) == 1:
            # Single tag: original behavior
            stash_markers = self.get_markers_by_tag(marker_tags[0], limit=clip_count * fetch_multiplier)
        elif marker_tags:
            # Multiple tags: fetch markers for each tag and combine
            per_tag_limit = (clip_count * fetch_multiplier) // len(marker_tags) + 1
            for tag in marker_tags:
                tag_markers = self.get_markers_by_tag(tag, limit=per_tag_limit)
                stash_markers.extend(tag_markers)
            import random
            random.shuffle(stash_markers)

        if not stash_markers:
            print("No markers found in Stash!")
            return {"status": "failed", "error": "No markers found in Stash for the specified filter"}
        print(f"Found {len(stash_markers)} markers from Stash")

        # Get song duration first so we know how many clips we actually need
        print(f"\n[2/5] Uploading song and detecting beats...")
        if progress_callback:
            progress_callback("fetching_markers", 25, "Uploading song and detecting beats...")
        song_data = self.upload_song(audio_path)
        if not song_data:
            print("Failed to upload song!")
            return {"status": "failed", "error": "Failed to upload audio file to ClipMash"}

        song_id = song_data["songId"]
        beats = song_data["beats"]
        beat_offsets = beats.get("offsets", [])
        song_duration = song_data.get("duration", 143)
        print(f"Got {len(beat_offsets)} beats, song duration: {song_duration:.1f}s")

        # Calculate minimum clips needed based on song duration and max clip length
        # Add 20% buffer to account for clip length variation
        avg_clip_duration = (min_clip_duration + max_clip_duration) / 2
        min_clips_needed = int((song_duration / avg_clip_duration) * 1.2)
        target_clips = max(clip_count, min_clips_needed)
        print(f"Target clips: {target_clips} (minimum needed: {min_clips_needed} for {song_duration:.1f}s audio)")

        # Import videos to ClipMash in batches, ensuring we get enough
        print(f"\n[3/5] Importing videos to ClipMash...")
        if progress_callback:
            progress_callback("importing", 35, "Importing videos to ClipMash...")

        imported = []
        markers_to_try = stash_markers.copy()
        batch_size = target_clips  # Try to import target_clips worth initially
        retry_count = 0
        max_retries = 3

        while len(imported) < min_clips_needed and markers_to_try and retry_count < max_retries:
            # Calculate how many more we need
            clips_needed = target_clips - len(imported)
            if clips_needed <= 0:
                break

            # Take a batch of markers to try
            batch_markers = markers_to_try[:clips_needed + 10]  # Request extra to account for failures
            markers_to_try = markers_to_try[clips_needed + 10:]

            if not batch_markers:
                break

            new_imported = self.import_videos_to_clipmash(batch_markers)
            imported.extend(new_imported)

            if len(imported) < min_clips_needed and markers_to_try:
                print(f"  Have {len(imported)} clips, need {min_clips_needed}. Fetching more...")
                retry_count += 1

        unique_videos = len(set(item["video_id"] for item in imported)) if imported else 0
        print(f"Ready: {unique_videos} videos, {len(imported)} marker-clips")

        if len(imported) == 0:
            print(f"ERROR: No videos could be imported!")
            return {"status": "failed", "error": f"Failed to import any videos from the {len(stash_markers)} markers found. Check if ClipMash can access the video files."}

        if len(imported) < min_clips_needed:
            print(f"Warning: Only got {len(imported)} clips, need {min_clips_needed} for full audio coverage")
            print(f"  Video may end before audio completes if clip durations are short")

        # Create markers in ClipMash
        print(f"Creating markers in ClipMash...")
        cm_markers = self.create_markers_in_clipmash(imported)
        print(f"Created {len(cm_markers)} markers")

        if not cm_markers:
            print("No markers available!")
            return {"status": "failed", "error": f"Failed to import videos - got {len(imported)} clips but couldn't create markers in ClipMash"}

        # Calculate total marker duration available
        total_marker_duration = sum(
            (m.get("end", m.get("start", 0) + 10) - m.get("start", 0))
            for m in cm_markers
        )
        print(f"Using {len(cm_markers)} markers ({total_marker_duration:.1f}s total content) for {song_duration:.1f}s audio")

        # Step 4: Get a new project ID and generate compilation
        print(f"\n[4/5] Generating compilation (this may take a while)...")
        if progress_callback:
            progress_callback("rendering", 50, "Generating compilation...")
        r = requests.get(f"{self.clipmash_url}/api/project/id")
        project_id = r.json().get("id", r.json()) if isinstance(r.json(), dict) else r.json()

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
            found_filename = None
            for item in finished:
                # Item can be a string (filename) or dict
                if isinstance(item, str):
                    if output_name in item:
                        found_filename = item
                        break
                elif isinstance(item, dict):
                    if item.get("id") == project_id or output_name in item.get("fileName", ""):
                        found_filename = item.get("fileName", output_name)
                        break

            if found_filename:
                # File appears in finished list - wait for it to be fully written
                # by checking that file size stabilizes
                video_path = self.CLIPMASH_CACHE / "videos" / "finished" / found_filename
                if video_path.exists():
                    file_size = video_path.stat().st_size
                    print(f"\n  Video file detected, waiting for write to complete...")

                    # Wait for file size to stabilize (no change for 2 seconds)
                    stable_count = 0
                    last_size = file_size
                    while stable_count < 2:
                        time.sleep(1)
                        try:
                            current_size = video_path.stat().st_size
                            if current_size == last_size and current_size > 0:
                                stable_count += 1
                            else:
                                stable_count = 0
                                last_size = current_size
                            print(f"  File size: {current_size / (1024*1024):.1f} MB", end="\r")
                        except Exception:
                            break

                    print(f"\n=== Done! ===")
                    print(f"Output filename: {found_filename} ({last_size / (1024*1024):.1f} MB)")
                    return {"filename": found_filename, "status": "completed"}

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

    def get_progress(self) -> dict:
        """Get current render progress from ClipMash."""
        try:
            r = requests.get(f"{self.clipmash_url}/api/progress", timeout=5)
            if r.text:
                progress = r.json()
                if progress:
                    for p in progress:
                        if p.get("itemsFinished") is not None and p.get("itemsTotal"):
                            return {
                                "finished": p["itemsFinished"],
                                "total": p["itemsTotal"],
                                "percent": (p["itemsFinished"] / p["itemsTotal"]) * 100,
                                "message": p.get("message", "Rendering..."),
                            }
        except Exception:
            pass
        return {"finished": 0, "total": 0, "percent": 0, "message": ""}

    def get_finished_videos(self) -> list:
        """Get list of finished videos from ClipMash."""
        try:
            r = requests.get(f"{self.clipmash_url}/api/project/finished", timeout=5)
            return r.json() if r.text else []
        except Exception:
            return []

    def download_finished_video(self, filename: str, output_path: str) -> bool:
        """Copy finished video from ClipMash cache to output path.

        Uses the shared ClipMash cache volume mounted at /clipmash-data.
        """
        import shutil

        source_path = self.CLIPMASH_CACHE / "videos" / "finished" / filename

        try:
            if not source_path.exists():
                print(f"Source video not found: {source_path}")
                return False

            # Copy file to output path
            shutil.copy2(source_path, output_path)
            return Path(output_path).exists()
        except Exception as e:
            print(f"Error copying video: {e}")
            return False


def main():
    """CLI entry point."""
    import argparse
    from dotenv import load_dotenv
    import os

    # Load config
    load_dotenv()

    parser = argparse.ArgumentParser(description="Automated PMV creation with ClipMash")
    parser.add_argument("--tag", "-t", action="append", help="Marker tag(s) to filter by. Can be specified multiple times (e.g., -t Blowjob_AI -t Cumshot)")
    parser.add_argument("--performer", "-p", help="Filter by performer name (exact match, more precise than --search)")
    parser.add_argument("--studio", help="Filter by studio name (exact match, more precise than --search)")
    parser.add_argument("--search", "-s", help="Free-text search query (less precise, searches all fields)")
    parser.add_argument("--audio", "-a", required=False, help="Path to audio file")
    parser.add_argument("--output", "-o", default="pmv_compilation", help="Output filename (without extension)")
    parser.add_argument("--clips", "-n", type=int, default=50, help="Number of marker sources to use (default: 50)")
    parser.add_argument("--seed", type=int, help="Random seed for reproducible marker selection")
    parser.add_argument("--list-tags", action="store_true", help="List available marker tags and exit")
    parser.add_argument("--cleanup", action="store_true", help="Clean up temporary clips directory and exit")

    args = parser.parse_args()

    auto = ClipMashAuto(
        stash_api_key=os.getenv("STASH_API_KEY", ""),
    )

    if not auto.check_health():
        print("Error: ClipMash is not running at http://localhost:5174")
        print("Start ClipMash before running this script.")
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
    if not args.tag and not args.search and not args.performer and not args.studio:
        parser.error("At least one of --tag, --search, --performer, or --studio is required")
    if not args.audio:
        parser.error("--audio is required for compilation")

    # Set random seed if provided (for reproducible runs)
    if args.seed is not None:
        import random
        random.seed(args.seed)
        print(f"Using random seed: {args.seed}")

    # Run the compilation
    result = auto.create_compilation(
        marker_tags=args.tag,  # list from action="append", or None
        audio_path=args.audio,
        output_name=args.output,
        clip_count=args.clips,
        search_query=args.search,
        performer=args.performer,
        studio=args.studio,
    )

    if result:
        print(f"\nSuccess! Video saved to: {result}")
    else:
        print("\nFailed to create compilation")
        sys.exit(1)


if __name__ == "__main__":
    main()
