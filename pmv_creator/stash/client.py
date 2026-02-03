"""GraphQL client for Stash API."""

import requests
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from pathlib import Path

from . import queries


class StashAPIError(Exception):
    """Exception raised for Stash API errors."""

    def __init__(self, errors: List[Dict[str, Any]]):
        self.errors = errors
        message = "; ".join(e.get("message", str(e)) for e in errors)
        super().__init__(f"Stash API error: {message}")


@dataclass
class Tag:
    """Stash tag."""

    id: str
    name: str
    description: Optional[str] = None
    scene_marker_count: int = 0


@dataclass
class SceneFile:
    """File information for a scene."""

    path: Path
    duration: float
    width: int
    height: int
    video_codec: Optional[str] = None


@dataclass
class Scene:
    """Stash scene."""

    id: str
    title: str
    files: List[SceneFile] = field(default_factory=list)
    rating: Optional[int] = None

    @property
    def primary_file(self) -> Optional[SceneFile]:
        """Get the primary (first) file for this scene."""
        return self.files[0] if self.files else None


@dataclass
class SceneMarker:
    """Stash scene marker."""

    id: str
    title: str
    seconds: float
    end_seconds: Optional[float]
    primary_tag: Tag
    tags: List[Tag]
    scene: Scene
    preview: Optional[str] = None
    stream: Optional[str] = None

    @property
    def duration(self) -> float:
        """Calculate marker duration."""
        if self.end_seconds is not None and self.end_seconds > self.seconds:
            return self.end_seconds - self.seconds
        return 10.0  # Default duration if end_seconds not set

    @property
    def all_tag_names(self) -> List[str]:
        """Get all tag names including primary."""
        names = [self.primary_tag.name]
        names.extend(t.name for t in self.tags if t.name != self.primary_tag.name)
        return names


class StashClient:
    """Client for interacting with Stash GraphQL API."""

    def __init__(self, url: str, api_key: str):
        """
        Initialize the Stash client.

        Args:
            url: Stash server URL (e.g., 'http://localhost:9999').
            api_key: API key for authentication.
        """
        self.base_url = url.rstrip("/")
        self.graphql_url = f"{self.base_url}/graphql"
        self.api_key = api_key

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Content-Type": "application/json",
                "ApiKey": api_key,
            }
        )

    def execute_query(
        self,
        query: str,
        variables: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Execute a GraphQL query.

        Args:
            query: GraphQL query string.
            variables: Optional variables for the query.

        Returns:
            Query result data.

        Raises:
            StashAPIError: If the API returns errors.
            requests.RequestException: For network errors.
        """
        payload = {"query": query}
        if variables:
            payload["variables"] = variables

        response = self.session.post(self.graphql_url, json=payload)
        response.raise_for_status()

        data = response.json()

        if "errors" in data:
            raise StashAPIError(data["errors"])

        return data.get("data", {})

    def test_connection(self) -> bool:
        """
        Test connection to Stash server.

        Returns:
            True if connection successful.
        """
        try:
            result = self.execute_query(queries.SYSTEM_STATUS)
            return "systemStatus" in result
        except Exception:
            return False

    def find_tags(self, search: Optional[str] = None, limit: int = 100) -> List[Tag]:
        """
        Find tags, optionally filtered by search term.

        Args:
            search: Optional search term.
            limit: Maximum number of results.

        Returns:
            List of Tag objects.
        """
        variables: Dict[str, Any] = {
            "filter": {
                "per_page": limit,
            }
        }

        if search:
            variables["filter"]["q"] = search

        result = self.execute_query(queries.FIND_TAGS, variables)

        tags = []
        for tag_data in result.get("findTags", {}).get("tags", []):
            tags.append(
                Tag(
                    id=tag_data["id"],
                    name=tag_data["name"],
                    description=tag_data.get("description"),
                    scene_marker_count=tag_data.get("scene_marker_count", 0),
                )
            )

        return tags

    def find_tag_by_name(self, name: str) -> Optional[Tag]:
        """
        Find a tag by exact name.

        Args:
            name: Tag name to find.

        Returns:
            Tag object or None if not found.
        """
        tags = self.find_tags(search=name, limit=50)
        for tag in tags:
            if tag.name.lower() == name.lower():
                return tag
        return None

    def find_scene_markers(
        self,
        tag_ids: Optional[List[str]] = None,
        tag_names: Optional[List[str]] = None,
        limit: int = 100,
        page: int = 1,
    ) -> List[SceneMarker]:
        """
        Find scene markers, optionally filtered by tags.

        Args:
            tag_ids: Optional list of tag IDs to filter by.
            tag_names: Optional list of tag names to filter by.
                      Will be converted to IDs automatically.
            limit: Maximum number of results per page.
            page: Page number (1-indexed).

        Returns:
            List of SceneMarker objects.
        """
        variables: Dict[str, Any] = {
            "filter": {
                "per_page": limit,
                "page": page,
            }
        }

        # Convert tag names to IDs if provided
        if tag_names and not tag_ids:
            tag_ids = []
            for name in tag_names:
                tag = self.find_tag_by_name(name)
                if tag:
                    tag_ids.append(tag.id)

        # Build tag filter
        if tag_ids:
            variables["scene_marker_filter"] = {
                "tags": {
                    "value": tag_ids,
                    "modifier": "INCLUDES",
                }
            }

        result = self.execute_query(queries.FIND_SCENE_MARKERS, variables)

        markers = []
        for marker_data in result.get("findSceneMarkers", {}).get("scene_markers", []):
            # Parse scene data
            scene_data = marker_data.get("scene", {})
            scene_files = []
            for file_data in scene_data.get("files", []):
                scene_files.append(
                    SceneFile(
                        path=Path(file_data.get("path", "")),
                        duration=float(file_data.get("duration", 0)),
                        width=int(file_data.get("width", 0)),
                        height=int(file_data.get("height", 0)),
                        video_codec=file_data.get("video_codec"),
                    )
                )

            scene = Scene(
                id=scene_data.get("id", ""),
                title=scene_data.get("title", ""),
                files=scene_files,
            )

            # Parse primary tag
            primary_tag_data = marker_data.get("primary_tag", {})
            primary_tag = Tag(
                id=primary_tag_data.get("id", ""),
                name=primary_tag_data.get("name", ""),
            )

            # Parse additional tags
            tags = []
            for tag_data in marker_data.get("tags", []):
                tags.append(
                    Tag(
                        id=tag_data.get("id", ""),
                        name=tag_data.get("name", ""),
                    )
                )

            markers.append(
                SceneMarker(
                    id=marker_data.get("id", ""),
                    title=marker_data.get("title", ""),
                    seconds=float(marker_data.get("seconds", 0)),
                    end_seconds=(
                        float(marker_data["end_seconds"])
                        if marker_data.get("end_seconds") is not None
                        else None
                    ),
                    primary_tag=primary_tag,
                    tags=tags,
                    scene=scene,
                    preview=marker_data.get("preview"),
                    stream=marker_data.get("stream"),
                )
            )

        return markers

    def find_all_scene_markers(
        self,
        tag_ids: Optional[List[str]] = None,
        tag_names: Optional[List[str]] = None,
        max_results: int = 1000,
    ) -> List[SceneMarker]:
        """
        Find all scene markers with pagination.

        Args:
            tag_ids: Optional list of tag IDs to filter by.
            tag_names: Optional list of tag names to filter by.
            max_results: Maximum total results to return.

        Returns:
            List of all SceneMarker objects.
        """
        all_markers = []
        page = 1
        page_size = 100

        while len(all_markers) < max_results:
            markers = self.find_scene_markers(
                tag_ids=tag_ids,
                tag_names=tag_names,
                limit=page_size,
                page=page,
            )

            if not markers:
                break

            all_markers.extend(markers)
            page += 1

            # Stop if we got fewer results than requested (last page)
            if len(markers) < page_size:
                break

        return all_markers[:max_results]
