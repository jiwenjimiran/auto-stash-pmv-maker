"""GraphQL queries for Stash API."""

# Query to find all tags
FIND_TAGS = """
query FindTags($filter: FindFilterType) {
    findTags(filter: $filter) {
        count
        tags {
            id
            name
            description
            scene_marker_count
        }
    }
}
"""

# Query to find scene markers with optional tag filtering
FIND_SCENE_MARKERS = """
query FindSceneMarkers($filter: FindFilterType, $scene_marker_filter: SceneMarkerFilterType) {
    findSceneMarkers(filter: $filter, scene_marker_filter: $scene_marker_filter) {
        count
        scene_markers {
            id
            title
            seconds
            end_seconds
            primary_tag {
                id
                name
            }
            tags {
                id
                name
            }
            scene {
                id
                title
                files {
                    path
                    duration
                    video_codec
                    width
                    height
                }
            }
            preview
            stream
        }
    }
}
"""

# Query to find scenes with their markers
FIND_SCENES_WITH_MARKERS = """
query FindScenes($filter: FindFilterType, $scene_filter: SceneFilterType) {
    findScenes(filter: $filter, scene_filter: $scene_filter) {
        count
        scenes {
            id
            title
            rating100
            scene_markers {
                id
                title
                seconds
                end_seconds
                primary_tag {
                    id
                    name
                }
                tags {
                    id
                    name
                }
            }
            files {
                path
                duration
                width
                height
            }
            tags {
                id
                name
            }
            performers {
                id
                name
            }
        }
    }
}
"""

# Query to get a single tag by name
FIND_TAG_BY_NAME = """
query FindTags($filter: FindFilterType) {
    findTags(filter: $filter) {
        tags {
            id
            name
        }
    }
}
"""

# System status query (useful for testing connection)
SYSTEM_STATUS = """
query SystemStatus {
    systemStatus {
        databaseSchema
        status
        appSchema
    }
}
"""
