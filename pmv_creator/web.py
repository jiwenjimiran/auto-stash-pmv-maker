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
    "stash_url": "http://host.docker.internal:9999",
    "stash_api_key": "",
    "clipmash_url": "http://clipmash:5174",
    "audio_tracks_dir": "./audio_tracks",
    "output_dir": "./output",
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


def generate_output_filename(output_dir: str, search_term: str) -> str:
    """Generate output filename with format pmv_<search>_<yyyy_mm_dd>(n).mp4"""
    import re
    from datetime import datetime

    # Clean search term for filename
    clean_term = re.sub(r'[^\w\s-]', '', search_term).strip()
    clean_term = re.sub(r'[\s]+', '_', clean_term)[:30]

    date_str = datetime.now().strftime("%Y_%m_%d")
    base_name = f"pmv_{clean_term}_{date_str}"

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    # Check for existing files with same base name
    existing = list(output_path.glob(f"{base_name}*.mp4"))

    if not existing:
        return f"{base_name}.mp4"

    # Find highest number suffix
    max_num = 0
    pattern = re.compile(rf"{re.escape(base_name)}(?:\((\d+)\))?\.mp4$")
    for f in existing:
        match = pattern.match(f.name)
        if match:
            num = int(match.group(1)) if match.group(1) else 0
            max_num = max(max_num, num)

    return f"{base_name}({max_num + 1}).mp4"


def run_compilation(
    performer: Optional[str],
    studio: Optional[str],
    search: Optional[str],
    tags: list,
    audio_path: str,
    output_dir: str,
    clip_count: Optional[int],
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
                "step": "init",
            }

        auto = ClipMashAuto(
            clipmash_url=settings.get("clipmash_url", "http://localhost:5174"),
            stash_url=settings.get("stash_url", "http://localhost:9999"),
            stash_api_key=settings.get("stash_api_key", ""),
        )

        with job_lock:
            current_job["message"] = "Checking ClipMash connection..."
            current_job["progress"] = 8
            current_job["step"] = "health_check"

        if not auto.check_health():
            with job_lock:
                current_job = {
                    "status": "failed",
                    "message": "ClipMash is not running. Start it first.",
                    "progress": 0,
                    "result": None,
                    "step": "failed",
                }
            return

        with job_lock:
            current_job["message"] = "Configuring Stash connection..."
            current_job["progress"] = 10

        # Push Stash config to ClipMash
        auto.ensure_stash_config()

        # Determine search term for filename
        if performer:
            search_term = performer
        elif studio:
            search_term = studio
        elif search:
            search_term = search
        elif tags:
            search_term = "_".join(tags[:3])
        else:
            search_term = "compilation"

        # Generate output filename
        output_name = generate_output_filename(output_dir, search_term)

        with job_lock:
            current_job["message"] = f"Fetching markers from Stash..."
            current_job["progress"] = 15
            current_job["step"] = "fetching_markers"

        def update_progress(step: str, progress: int, message: str):
            """Callback to update job progress during compilation."""
            with job_lock:
                current_job["step"] = step
                current_job["progress"] = progress
                current_job["message"] = message

        result = auto.create_compilation(
            marker_tags=tags if tags else None,
            audio_path=audio_path,
            output_name=output_name,
            clip_count=clip_count if clip_count else 100,
            search_query=search if search else None,
            performer=performer if performer else None,
            studio=studio if studio else None,
            progress_callback=update_progress,
        )

        if result and isinstance(result, dict) and result.get("status") == "completed":
            # Copy video from ClipMash container to output directory
            filename = result.get("filename", output_name)
            dest_path = Path(output_dir) / filename

            with job_lock:
                current_job["message"] = f"Copying video to output directory..."
                current_job["progress"] = 95
                current_job["step"] = "copying"

            # Ensure output directory exists
            dest_path.parent.mkdir(parents=True, exist_ok=True)

            # Copy from ClipMash container
            if auto.download_finished_video(filename, str(dest_path)):
                # Clean up temporary files
                clips_deleted = auto.cleanup_clips_directory()
                auto.cleanup_finished_video(filename)
                music_deleted = auto.cleanup_old_music(keep_recent=5)

                cleanup_msg = ""
                if clips_deleted > 0 or music_deleted > 0:
                    cleanup_msg = f" (cleaned {clips_deleted} clips, {music_deleted} old songs)"

                with job_lock:
                    current_job = {
                        "status": "completed",
                        "message": f"Done! Video saved to: {dest_path}{cleanup_msg}",
                        "progress": 100,
                        "result": str(dest_path),
                        "step": "done",
                    }
            else:
                # Fallback: try direct path if volumes are shared
                clipmash_path = Path(f"/app/data/cache/videos/finished/{filename}")
                if clipmash_path.exists():
                    import shutil
                    shutil.copy2(clipmash_path, dest_path)
                    with job_lock:
                        current_job = {
                            "status": "completed",
                            "message": f"Done! Video saved to: {dest_path}",
                            "progress": 100,
                            "result": str(dest_path),
                            "step": "done",
                        }
                else:
                    with job_lock:
                        current_job = {
                            "status": "failed",
                            "message": f"Render completed but failed to copy video. File: {filename}",
                            "progress": 0,
                            "result": None,
                            "step": "failed",
                        }
        elif result:
            # Old-style string result (shouldn't happen with updated code)
            with job_lock:
                current_job = {
                    "status": "completed",
                    "message": f"Done! Video: {result}",
                    "progress": 100,
                    "result": str(result),
                    "step": "done",
                }
        else:
            with job_lock:
                current_job = {
                    "status": "failed",
                    "message": "Failed to create compilation",
                    "progress": 0,
                    "result": None,
                    "step": "failed",
                }

    except Exception as e:
        import traceback
        traceback.print_exc()
        with job_lock:
            current_job = {
                "status": "failed",
                "message": f"Error: {str(e)}",
                "progress": 0,
                "result": None,
                "step": "failed",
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
            height: 8px;
            background: #333;
            border-radius: 4px;
            margin-top: 10px;
            overflow: hidden;
        }
        .progress-bar-inner {
            height: 100%;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            transition: width 0.3s ease;
        }
        .status-detail {
            font-size: 0.85em;
            color: #888;
            margin-top: 8px;
        }
        .step-indicator {
            display: flex;
            gap: 5px;
            margin-top: 10px;
            flex-wrap: wrap;
        }
        .step {
            padding: 4px 8px;
            border-radius: 3px;
            font-size: 0.75em;
            background: #333;
            color: #666;
        }
        .step.active {
            background: #1e3a5f;
            color: #00d4ff;
        }
        .step.done {
            background: #1e5f3a;
            color: #00ff88;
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
                    <select id="clipCount" name="clipCount">
                        <option value="auto" selected>Auto (3s clips)</option>
                        <option value="30">30</option>
                        <option value="50">50</option>
                        <option value="75">75</option>
                        <option value="100">100</option>
                        <option value="150">150</option>
                    </select>
                    <p class="help">Auto calculates based on audio duration</p>
                </div>
                <div>
                    <label for="outputDir">Output Directory</label>
                    <input type="text" id="outputDir" name="outputDir" value="{{ settings.output_dir }}">
                </div>
            </div>
        </div>

        <button type="submit" id="submitBtn">Create PMV</button>
    </form>

    <div id="status" class="status idle">
        <strong>Status:</strong> <span id="statusText">Ready</span>
        <div class="progress-bar"><div class="progress-bar-inner" id="progressBar" style="width: 0%"></div></div>
        <div class="status-detail" id="statusDetail"></div>
        <div class="step-indicator" id="stepIndicator">
            <span class="step" data-step="init">Init</span>
            <span class="step" data-step="health_check">Check</span>
            <span class="step" data-step="fetching_markers">Markers</span>
            <span class="step" data-step="importing">Import</span>
            <span class="step" data-step="rendering">Render</span>
            <span class="step" data-step="copying">Copy</span>
            <span class="step" data-step="done">Done</span>
        </div>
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

        // Step order for progress tracking
        const stepOrder = ['init', 'health_check', 'fetching_markers', 'importing', 'rendering', 'copying', 'done'];

        function updateStepIndicator(currentStep) {
            const steps = document.querySelectorAll('.step');
            const currentIndex = stepOrder.indexOf(currentStep);

            steps.forEach((step, idx) => {
                const stepName = step.dataset.step;
                const stepIndex = stepOrder.indexOf(stepName);

                step.classList.remove('active', 'done');
                if (stepIndex < currentIndex) {
                    step.classList.add('done');
                } else if (stepIndex === currentIndex) {
                    step.classList.add('active');
                }
            });
        }

        // Poll job status
        function pollStatus() {
            fetch('/api/status')
                .then(r => r.json())
                .then(job => {
                    const statusDiv = document.getElementById('status');
                    const statusText = document.getElementById('statusText');
                    const progressBar = document.getElementById('progressBar');
                    const statusDetail = document.getElementById('statusDetail');
                    const submitBtn = document.getElementById('submitBtn');

                    statusDiv.className = 'status ' + job.status;
                    statusText.textContent = job.message || job.status;
                    progressBar.style.width = job.progress + '%';
                    submitBtn.disabled = job.status === 'running';

                    // Update step indicator
                    if (job.step) {
                        updateStepIndicator(job.step);
                    }

                    // Show render progress detail if available
                    if (job.render_progress) {
                        const rp = job.render_progress;
                        statusDetail.textContent = `Rendering: ${rp.finished}/${rp.total} clips (${rp.percent.toFixed(0)}%)`;
                    } else if (job.status === 'idle') {
                        statusDetail.textContent = '';
                    } else if (job.status === 'completed') {
                        statusDetail.textContent = 'Video generation complete!';
                    } else if (job.status === 'failed') {
                        statusDetail.textContent = '';
                    }

                    if (job.status === 'running') {
                        setTimeout(pollStatus, 1500);
                    }
                });
        }

        // Form submission
        document.getElementById('createForm').addEventListener('submit', function(e) {
            e.preventDefault();

            const filterType = document.querySelector('input[name="filterType"]:checked').value;

            // Clip count: auto means server calculates based on audio duration
            const clipCountValue = document.getElementById('clipCount').value;
            let clipCount = clipCountValue === 'auto' ? null : parseInt(clipCountValue);

            const data = {
                performer: filterType === 'performer' ? document.getElementById('performer').value : '',
                studio: filterType === 'studio' ? document.getElementById('studio').value : '',
                search: filterType === 'search' ? document.getElementById('search').value : '',
                tags: document.getElementById('tags').value,
                audio: document.getElementById('audio').value,
                clipCount: clipCount,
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
        job = current_job.copy()

    # If job is running and in rendering step, get progress from ClipMash
    if job.get("status") == "running" and job.get("step") in ["rendering", "importing"]:
        try:
            settings = load_settings()
            auto = ClipMashAuto(
                clipmash_url=settings.get("clipmash_url", "http://localhost:5174"),
                stash_url=settings.get("stash_url", "http://localhost:9999"),
                stash_api_key=settings.get("stash_api_key", ""),
            )
            progress = auto.get_progress()
            if progress.get("total", 0) > 0:
                job["render_progress"] = progress
                # Calculate overall progress: 50-90% is rendering
                render_pct = progress["percent"]
                job["progress"] = 50 + int(render_pct * 0.4)  # 50% + up to 40%
        except Exception:
            pass

    return jsonify(job)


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

    # Parse tags - handle both string ("tag1, tag2") and list (["tag1", "tag2"]) formats
    tags_input = data.get("tags", "")
    if isinstance(tags_input, list):
        tags = [t.strip() for t in tags_input if isinstance(t, str) and t.strip()]
    elif isinstance(tags_input, str):
        tags = [t.strip() for t in tags_input.split(",") if t.strip()]
    else:
        tags = []

    # Clip count - None means auto (server will calculate based on audio duration)
    clip_count = data.get("clipCount")  # None = auto, otherwise use provided value

    # Helper to safely get string value
    def get_str(key, default=""):
        val = data.get(key, default)
        if isinstance(val, str):
            return val.strip() or None
        return None

    # Handle audio path - could be full path, relative path, or just filename
    audio_path = data.get("audio", "")
    if audio_path and not Path(audio_path).is_absolute():
        # Try to find it in the audio tracks directory
        audio_dir = settings.get("audio_tracks_dir", "")
        if audio_dir:
            full_path = Path(audio_dir) / audio_path
            if full_path.exists():
                audio_path = str(full_path)
            else:
                # Maybe it's just a filename - search for it
                for f in Path(audio_dir).rglob("*"):
                    if f.name == audio_path or str(f.relative_to(audio_dir)) == audio_path:
                        audio_path = str(f)
                        break

    # Start background thread
    thread = threading.Thread(
        target=run_compilation,
        args=(
            get_str("performer"),
            get_str("studio"),
            get_str("search"),
            tags,
            audio_path,
            get_str("outputDir") or settings.get("output_dir", ""),
            clip_count,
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
