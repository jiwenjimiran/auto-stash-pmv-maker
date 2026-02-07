"""Simple web interface for PMV Creator."""

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, render_template_string, request

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from pmv_creator.clipmash_auto import ClipMashAuto

app = Flask(__name__)

# Settings file for persistence
SETTINGS_FILE = Path(__file__).parent.parent / "settings.json"

# Default settings
DEFAULT_SETTINGS = {
    "stash_url": "http://localhost:9999",
    "stash_api_key": "",
    "clipmash_url": "http://localhost:5174",
    "audio_tracks_dir": "./audio_tracks",
    "output_dir": "./output",
    "default_clip_count": 50,
}


def load_settings() -> dict:
    """Load settings from file or return defaults."""
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r") as f:
                saved = json.load(f)
                # Merge with defaults for any missing keys
                return {**DEFAULT_SETTINGS, **saved}
        except Exception:
            pass
    return DEFAULT_SETTINGS.copy()


def save_settings(settings: dict) -> None:
    """Save settings to file."""
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


def get_audio_files(audio_dir: str) -> list:
    """Get list of audio files from the audio directory."""
    audio_extensions = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".aac"}
    audio_path = Path(audio_dir)
    if not audio_path.exists():
        return []

    files = []
    for path in audio_path.rglob("*"):
        if path.is_file() and path.suffix.lower() in audio_extensions:
            files.append({
                "path": str(path),
                "name": path.name,
                "relative": str(path.relative_to(audio_path)),
            })

    files.sort(key=lambda x: x["name"].lower())
    return files


# Current job state
current_job = {
    "status": "idle",  # idle, running, completed, failed
    "message": "",
    "progress": 0,
    "result": None,
}
job_lock = threading.Lock()


def run_compilation(
    performer: Optional[str],
    studio: Optional[str],
    search: Optional[str],
    tags: list,
    audio_path: str,
    output_dir: str,
    clip_count: int,
    settings: dict,
):
    """Run the compilation in a background thread."""
    global current_job

    try:
        with job_lock:
            current_job = {
                "status": "running",
                "message": "Initializing...",
                "progress": 5,
                "result": None,
            }

        auto = ClipMashAuto(
            clipmash_url=settings.get("clipmash_url", "http://localhost:5174"),
            stash_url=settings.get("stash_url", "http://localhost:9999"),
            stash_api_key=settings.get("stash_api_key", ""),
        )

        with job_lock:
            current_job["message"] = "Checking ClipMash..."
            current_job["progress"] = 10

        if not auto.check_health():
            with job_lock:
                current_job = {
                    "status": "failed",
                    "message": "ClipMash is not running. Start it first.",
                    "progress": 0,
                    "result": None,
                }
            return

        # Generate output name
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        if performer:
            name_str = performer.replace(" ", "_")[:20]
        elif studio:
            name_str = studio.replace(" ", "_")[:20]
        elif search:
            name_str = search.replace(" ", "_")[:20]
        elif tags:
            name_str = "_".join(t[:10] for t in tags[:3])
        else:
            name_str = "pmv"

        output_name = f"pmv_{name_str}_{timestamp}.mp4"

        with job_lock:
            current_job["message"] = "Creating compilation..."
            current_job["progress"] = 20

        result = auto.create_compilation(
            marker_tags=tags if tags else None,
            audio_path=audio_path,
            output_name=output_name,
            clip_count=clip_count,
            search_query=search if search else None,
            performer=performer if performer else None,
            studio=studio if studio else None,
        )

        if result:
            # Move to output directory if specified
            output_path = result
            if output_dir:
                import shutil
                dest = Path(output_dir) / Path(result).name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if Path(result).exists():
                    shutil.move(result, dest)
                    output_path = str(dest)

            with job_lock:
                current_job = {
                    "status": "completed",
                    "message": f"Done! Video saved to: {output_path}",
                    "progress": 100,
                    "result": output_path,
                }
        else:
            with job_lock:
                current_job = {
                    "status": "failed",
                    "message": "Failed to create compilation",
                    "progress": 0,
                    "result": None,
                }

    except Exception as e:
        with job_lock:
            current_job = {
                "status": "failed",
                "message": f"Error: {str(e)}",
                "progress": 0,
                "result": None,
            }


HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>PMV Creator</title>
    <style>
        * { box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            max-width: 800px;
            margin: 0 auto;
            padding: 20px;
            background: #1a1a2e;
            color: #eee;
        }
        h1 { color: #00d4ff; margin-bottom: 5px; }
        .subtitle { color: #888; margin-bottom: 20px; }
        .section {
            background: #16213e;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
        }
        .section h2 {
            margin-top: 0;
            color: #00d4ff;
            font-size: 1.1em;
            border-bottom: 1px solid #333;
            padding-bottom: 10px;
        }
        label {
            display: block;
            margin-bottom: 5px;
            color: #aaa;
            font-size: 0.9em;
        }
        input[type="text"], input[type="number"], select {
            width: 100%;
            padding: 10px;
            border: 1px solid #333;
            border-radius: 4px;
            background: #0f0f23;
            color: #eee;
            margin-bottom: 15px;
            font-size: 14px;
        }
        input:focus, select:focus {
            outline: none;
            border-color: #00d4ff;
        }
        .row {
            display: flex;
            gap: 15px;
        }
        .row > div { flex: 1; }
        button {
            background: #00d4ff;
            color: #000;
            border: none;
            padding: 12px 24px;
            border-radius: 4px;
            cursor: pointer;
            font-size: 16px;
            font-weight: bold;
        }
        button:hover { background: #00b8e6; }
        button:disabled {
            background: #555;
            color: #888;
            cursor: not-allowed;
        }
        .btn-secondary {
            background: #333;
            color: #eee;
        }
        .btn-secondary:hover { background: #444; }
        .status {
            padding: 15px;
            border-radius: 4px;
            margin-top: 20px;
        }
        .status.idle { background: #333; }
        .status.running { background: #1e3a5f; }
        .status.completed { background: #1e5f3a; }
        .status.failed { background: #5f1e1e; }
        .progress-bar {
            height: 4px;
            background: #333;
            border-radius: 2px;
            margin-top: 10px;
            overflow: hidden;
        }
        .progress-bar-inner {
            height: 100%;
            background: #00d4ff;
            transition: width 0.3s ease;
        }
        .help {
            font-size: 0.85em;
            color: #666;
            margin-top: -10px;
            margin-bottom: 15px;
        }
        .filter-type {
            display: flex;
            gap: 10px;
            margin-bottom: 15px;
        }
        .filter-type label {
            display: flex;
            align-items: center;
            gap: 5px;
            cursor: pointer;
            color: #eee;
        }
        .filter-type input[type="radio"] {
            width: auto;
            margin: 0;
        }
    </style>
</head>
<body>
    <h1>PMV Creator</h1>
    <p class="subtitle">Generate beat-synchronized compilation videos from Stash markers</p>

    <form id="createForm">
        <div class="section">
            <h2>Filter Scenes</h2>

            <div class="filter-type">
                <label><input type="radio" name="filterType" value="performer" checked> Performer</label>
                <label><input type="radio" name="filterType" value="studio"> Studio</label>
                <label><input type="radio" name="filterType" value="search"> Search</label>
                <label><input type="radio" name="filterType" value="tags"> Tags Only</label>
            </div>

            <div id="filterPerformer">
                <label for="performer">Performer Name</label>
                <input type="text" id="performer" name="performer" placeholder="e.g., Mia Malkova">
                <p class="help">Exact match by performer ID (most precise)</p>
            </div>

            <div id="filterStudio" style="display: none;">
                <label for="studio">Studio Name</label>
                <input type="text" id="studio" name="studio" placeholder="e.g., Brazzers">
                <p class="help">Exact match by studio ID</p>
            </div>

            <div id="filterSearch" style="display: none;">
                <label for="search">Search Query</label>
                <input type="text" id="search" name="search" placeholder="Free-text search">
                <p class="help">Searches all fields (less precise)</p>
            </div>

            <label for="tags">Marker Tags (optional, comma-separated)</label>
            <input type="text" id="tags" name="tags" placeholder="e.g., Blowjob_AI, Cumshot">
            <p class="help">Filter markers by tag. Multiple tags are OR'd together.</p>
        </div>

        <div class="section">
            <h2>Audio Track</h2>
            <label for="audio">Select Audio File</label>
            <select id="audio" name="audio">
                <option value="">Loading...</option>
            </select>
            <button type="button" class="btn-secondary" onclick="refreshAudio()" style="margin-top: -5px; padding: 8px 16px; font-size: 12px;">Refresh List</button>
        </div>

        <div class="section">
            <h2>Options</h2>
            <div class="row">
                <div>
                    <label for="clipCount">Number of Clips</label>
                    <input type="number" id="clipCount" name="clipCount" value="50" min="10" max="200">
                </div>
                <div>
                    <label for="outputDir">Output Directory</label>
                    <input type="text" id="outputDir" name="outputDir" placeholder="Leave blank for default">
                </div>
            </div>
        </div>

        <button type="submit" id="submitBtn">Create PMV</button>
    </form>

    <div id="status" class="status idle">
        <strong>Status:</strong> <span id="statusText">Ready</span>
        <div class="progress-bar"><div class="progress-bar-inner" id="progressBar" style="width: 0%"></div></div>
    </div>

    <div class="section" style="margin-top: 20px;">
        <h2>Settings</h2>
        <div class="row">
            <div>
                <label for="stashUrl">Stash URL</label>
                <input type="text" id="stashUrl" value="{{ settings.stash_url }}">
            </div>
            <div>
                <label for="clipmashUrl">ClipMash URL</label>
                <input type="text" id="clipmashUrl" value="{{ settings.clipmash_url }}">
            </div>
        </div>
        <label for="stashApiKey">Stash API Key</label>
        <input type="text" id="stashApiKey" value="{{ settings.stash_api_key }}">
        <label for="audioTracksDir">Audio Tracks Directory</label>
        <input type="text" id="audioTracksDir" value="{{ settings.audio_tracks_dir }}">
        <button type="button" class="btn-secondary" onclick="saveSettings()">Save Settings</button>
    </div>

    <script>
        // Filter type switching
        document.querySelectorAll('input[name="filterType"]').forEach(radio => {
            radio.addEventListener('change', function() {
                document.getElementById('filterPerformer').style.display = this.value === 'performer' ? 'block' : 'none';
                document.getElementById('filterStudio').style.display = this.value === 'studio' ? 'block' : 'none';
                document.getElementById('filterSearch').style.display = this.value === 'search' ? 'block' : 'none';
            });
        });

        // Load audio files
        function refreshAudio() {
            fetch('/api/audio')
                .then(r => r.json())
                .then(files => {
                    const select = document.getElementById('audio');
                    select.innerHTML = '';
                    if (files.length === 0) {
                        select.innerHTML = '<option value="">No audio files found</option>';
                    } else {
                        files.forEach(f => {
                            const opt = document.createElement('option');
                            opt.value = f.path;
                            opt.textContent = f.relative;
                            select.appendChild(opt);
                        });
                    }
                })
                .catch(e => {
                    document.getElementById('audio').innerHTML = '<option value="">Error loading audio</option>';
                });
        }
        refreshAudio();

        // Poll job status
        function pollStatus() {
            fetch('/api/status')
                .then(r => r.json())
                .then(job => {
                    const statusDiv = document.getElementById('status');
                    const statusText = document.getElementById('statusText');
                    const progressBar = document.getElementById('progressBar');
                    const submitBtn = document.getElementById('submitBtn');

                    statusDiv.className = 'status ' + job.status;
                    statusText.textContent = job.message || job.status;
                    progressBar.style.width = job.progress + '%';
                    submitBtn.disabled = job.status === 'running';

                    if (job.status === 'running') {
                        setTimeout(pollStatus, 1000);
                    }
                });
        }

        // Form submission
        document.getElementById('createForm').addEventListener('submit', function(e) {
            e.preventDefault();

            const filterType = document.querySelector('input[name="filterType"]:checked').value;
            const data = {
                performer: filterType === 'performer' ? document.getElementById('performer').value : '',
                studio: filterType === 'studio' ? document.getElementById('studio').value : '',
                search: filterType === 'search' ? document.getElementById('search').value : '',
                tags: document.getElementById('tags').value,
                audio: document.getElementById('audio').value,
                clipCount: parseInt(document.getElementById('clipCount').value) || 50,
                outputDir: document.getElementById('outputDir').value,
            };

            if (!data.performer && !data.studio && !data.search && !data.tags) {
                alert('Please specify a performer, studio, search query, or tags');
                return;
            }
            if (!data.audio) {
                alert('Please select an audio file');
                return;
            }

            fetch('/api/create', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(data),
            })
            .then(r => r.json())
            .then(result => {
                if (result.error) {
                    alert('Error: ' + result.error);
                } else {
                    pollStatus();
                }
            });
        });

        // Save settings
        function saveSettings() {
            const data = {
                stash_url: document.getElementById('stashUrl').value,
                stash_api_key: document.getElementById('stashApiKey').value,
                clipmash_url: document.getElementById('clipmashUrl').value,
                audio_tracks_dir: document.getElementById('audioTracksDir').value,
            };

            fetch('/api/settings', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(data),
            })
            .then(r => r.json())
            .then(result => {
                if (result.success) {
                    alert('Settings saved!');
                    refreshAudio();
                }
            });
        }

        // Initial status check
        pollStatus();
    </script>
</body>
</html>
"""


@app.route("/")
def index():
    settings = load_settings()
    return render_template_string(HTML_TEMPLATE, settings=settings)


@app.route("/api/audio")
def api_audio():
    settings = load_settings()
    files = get_audio_files(settings.get("audio_tracks_dir", "./audio_tracks"))
    return jsonify(files)


@app.route("/api/status")
def api_status():
    with job_lock:
        return jsonify(current_job)


@app.route("/api/settings", methods=["POST"])
def api_settings():
    data = request.json
    settings = load_settings()
    settings.update({
        "stash_url": data.get("stash_url", settings["stash_url"]),
        "stash_api_key": data.get("stash_api_key", settings["stash_api_key"]),
        "clipmash_url": data.get("clipmash_url", settings["clipmash_url"]),
        "audio_tracks_dir": data.get("audio_tracks_dir", settings["audio_tracks_dir"]),
    })
    save_settings(settings)
    return jsonify({"success": True})


@app.route("/api/create", methods=["POST"])
def api_create():
    global current_job

    with job_lock:
        if current_job["status"] == "running":
            return jsonify({"error": "A job is already running"})

    data = request.json
    settings = load_settings()

    # Parse tags
    tags_str = data.get("tags", "").strip()
    tags = [t.strip() for t in tags_str.split(",") if t.strip()] if tags_str else []

    # Start background thread
    thread = threading.Thread(
        target=run_compilation,
        args=(
            data.get("performer", "").strip() or None,
            data.get("studio", "").strip() or None,
            data.get("search", "").strip() or None,
            tags,
            data.get("audio", ""),
            data.get("outputDir", "").strip() or settings.get("output_dir", ""),
            data.get("clipCount", 50),
            settings,
        ),
    )
    thread.daemon = True
    thread.start()

    return jsonify({"success": True})


def main():
    """Run the web server."""
    import argparse

    parser = argparse.ArgumentParser(description="PMV Creator Web Interface")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--port", type=int, default=5889, help="Port to bind to")
    args = parser.parse_args()

    print(f"Starting PMV Creator web interface at http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
