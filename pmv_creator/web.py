"""Simple web interface for PMV Creator with job queue support."""

import json
import os
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Dict, Any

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


@dataclass
class Job:
    """Represents a PMV creation job."""
    id: str
    params: Dict[str, Any]
    status: str = "queued"  # queued, running, completed, failed
    message: str = "Waiting in queue..."
    progress: int = 0
    step: str = "queued"
    result: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    logs: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "id": self.id,
            "params": self.params,
            "status": self.status,
            "message": self.message,
            "progress": self.progress,
            "step": self.step,
            "result": self.result,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "logs": self.logs[-50:],  # Last 50 log entries
            "description": self._get_description(),
        }

    def _get_description(self) -> str:
        """Get a human-readable description of the job."""
        p = self.params
        if p.get("performer"):
            return f"Performer: {p['performer']}"
        elif p.get("studio"):
            return f"Studio: {p['studio']}"
        elif p.get("search"):
            return f"Search: {p['search']}"
        elif p.get("tags"):
            return f"Tags: {p['tags']}"
        return "PMV Job"

    def log(self, message: str):
        """Add a log entry."""
        timestamp = time.strftime("%H:%M:%S")
        self.logs.append(f"[{timestamp}] {message}")


class JobManager:
    """Manages the job queue and execution."""

    def __init__(self):
        self.queue: deque[Job] = deque()
        self.current: Optional[Job] = None
        self.history: List[Job] = []
        self.lock = threading.Lock()
        self.worker_thread: Optional[threading.Thread] = None
        self._running = True

    def add_job(self, params: dict) -> Job:
        """Add a new job to the queue."""
        job = Job(
            id=str(uuid.uuid4())[:8],
            params=params,
        )
        with self.lock:
            self.queue.append(job)
            queue_pos = len(self.queue)

        job.message = f"Queued (position {queue_pos})"
        job.log(f"Job created - {job._get_description()}")

        self._ensure_worker()
        return job

    def get_job(self, job_id: str) -> Optional[Job]:
        """Get a job by ID."""
        with self.lock:
            if self.current and self.current.id == job_id:
                return self.current
            for job in self.queue:
                if job.id == job_id:
                    return job
            for job in self.history:
                if job.id == job_id:
                    return job
        return None

    def cancel_job(self, job_id: str) -> bool:
        """Cancel a queued job (cannot cancel running job)."""
        with self.lock:
            for i, job in enumerate(self.queue):
                if job.id == job_id:
                    self.queue.remove(job)
                    job.status = "cancelled"
                    job.message = "Cancelled by user"
                    job.log("Job cancelled")
                    self.history.append(job)
                    return True
        return False

    def get_status(self) -> dict:
        """Get current queue status."""
        with self.lock:
            return {
                "current": self.current.to_dict() if self.current else None,
                "queue": [j.to_dict() for j in self.queue],
                "history": [j.to_dict() for j in reversed(self.history[-10:])],
            }

    def _ensure_worker(self):
        """Ensure worker thread is running."""
        if self.worker_thread is None or not self.worker_thread.is_alive():
            self.worker_thread = threading.Thread(target=self._worker, daemon=True)
            self.worker_thread.start()

    def _worker(self):
        """Worker thread that processes jobs from the queue."""
        while self._running:
            job = None
            with self.lock:
                if self.queue:
                    job = self.queue.popleft()
                    self.current = job
                    # Update queue positions for remaining jobs
                    for i, j in enumerate(self.queue):
                        j.message = f"Queued (position {i + 1})"

            if job:
                job.status = "running"
                job.started_at = time.time()
                job.message = "Starting..."
                job.log("Job started")

                try:
                    self._run_job(job)
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    job.status = "failed"
                    job.message = f"Error: {str(e)}"
                    job.log(f"ERROR: {str(e)}")
                finally:
                    job.finished_at = time.time()
                    with self.lock:
                        self.current = None
                        self.history.append(job)
                        # Keep only last 10 in history
                        if len(self.history) > 10:
                            self.history = self.history[-10:]
            else:
                time.sleep(0.5)  # Wait for new jobs

    def _run_job(self, job: Job):
        """Execute a single job."""
        settings = load_settings()
        params = job.params

        job.step = "init"
        job.progress = 5
        job.message = "Initializing..."
        job.log("Loading settings...")

        auto = ClipMashAuto(
            clipmash_url=settings.get("clipmash_url", "http://localhost:5174"),
            stash_url=settings.get("stash_url", "http://localhost:9999"),
            stash_api_key=settings.get("stash_api_key", ""),
        )

        job.step = "health_check"
        job.progress = 8
        job.message = "Checking ClipMash connection..."
        job.log("Checking ClipMash health...")

        if not auto.check_health():
            job.status = "failed"
            job.message = "ClipMash is not running"
            job.log("ERROR: ClipMash health check failed")
            return

        job.log("ClipMash is healthy")
        job.progress = 10
        job.message = "Configuring Stash connection..."
        auto.ensure_stash_config()
        job.log("Stash credentials configured")

        # Determine search term for filename
        if params.get("performer"):
            search_term = params["performer"]
        elif params.get("studio"):
            search_term = params["studio"]
        elif params.get("search"):
            search_term = params["search"]
        elif params.get("tags"):
            tags = params["tags"]
            if isinstance(tags, list):
                search_term = "_".join(tags[:3])
            else:
                search_term = tags.split(",")[0].strip()
        else:
            search_term = "compilation"

        output_dir = params.get("output_dir") or settings.get("output_dir", "")
        output_name = generate_output_filename(output_dir, search_term)
        job.log(f"Output filename: {output_name}")

        job.step = "fetching_markers"
        job.progress = 15
        job.message = "Fetching markers from Stash..."
        job.log("Querying Stash for markers...")

        # Parse tags
        tags = params.get("tags", "")
        if isinstance(tags, list):
            tag_list = [t.strip() for t in tags if t.strip()]
        elif isinstance(tags, str):
            tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        else:
            tag_list = []

        def update_progress(step: str, progress: int, message: str):
            """Callback to update job progress."""
            job.step = step
            job.progress = progress
            job.message = message
            job.log(message)

        result = auto.create_compilation(
            marker_tags=tag_list if tag_list else None,
            audio_path=params.get("audio", ""),
            output_name=output_name,
            clip_count=params.get("clip_count") or 100,
            search_query=params.get("search") or None,
            performer=params.get("performer") or None,
            studio=params.get("studio") or None,
            progress_callback=update_progress,
        )

        if not result:
            job.status = "failed"
            job.message = "Failed to create compilation (unknown error)"
            job.log("ERROR: create_compilation returned None")
            return

        if isinstance(result, dict) and result.get("status") == "failed":
            error_msg = result.get("error", "Unknown error")
            job.status = "failed"
            job.message = error_msg
            job.log(f"ERROR: {error_msg}")
            return

        if isinstance(result, dict) and result.get("status") == "completed":
            filename = result.get("filename", output_name)
            dest_path = Path(output_dir) / filename

            job.step = "copying"
            job.progress = 95
            job.message = "Copying video to output directory..."
            job.log(f"Copying to {dest_path}...")

            dest_path.parent.mkdir(parents=True, exist_ok=True)

            if auto.download_finished_video(filename, str(dest_path)):
                clips_deleted = auto.cleanup_clips_directory()
                auto.cleanup_finished_video(filename)
                music_deleted = auto.cleanup_old_music(keep_recent=5)

                job.log(f"Cleanup: {clips_deleted} clips, {music_deleted} old songs removed")

                job.step = "done"
                job.status = "completed"
                job.progress = 100
                job.message = f"Done! Saved to: {dest_path}"
                job.result = str(dest_path)
                job.log(f"SUCCESS: Video saved to {dest_path}")
            else:
                # Try fallback path
                clipmash_path = Path(f"/clipmash-data/cache/videos/finished/{filename}")
                if clipmash_path.exists():
                    import shutil
                    shutil.copy2(clipmash_path, dest_path)
                    job.step = "done"
                    job.status = "completed"
                    job.progress = 100
                    job.message = f"Done! Saved to: {dest_path}"
                    job.result = str(dest_path)
                    job.log(f"SUCCESS: Video saved to {dest_path} (fallback path)")
                else:
                    job.status = "failed"
                    job.message = f"Failed to copy video: {filename}"
                    job.log(f"ERROR: Could not find finished video at {clipmash_path}")


def generate_output_filename(output_dir: str, search_term: str) -> str:
    """Generate output filename with format pmv_<search>_<yyyy_mm_dd>(n).mp4"""
    import re
    from datetime import datetime

    clean_term = re.sub(r'[^\w\s-]', '', search_term).strip()
    clean_term = re.sub(r'[\s]+', '_', clean_term)[:30]

    date_str = datetime.now().strftime("%Y_%m_%d")
    base_name = f"pmv_{clean_term}_{date_str}"

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    existing = list(output_path.glob(f"{base_name}*.mp4"))

    if not existing:
        return f"{base_name}.mp4"

    max_num = 0
    pattern = re.compile(rf"{re.escape(base_name)}(?:\((\d+)\))?\.mp4$")
    for f in existing:
        match = pattern.match(f.name)
        if match:
            num = int(match.group(1)) if match.group(1) else 0
            max_num = max(max_num, num)

    return f"{base_name}({max_num + 1}).mp4"


# Global job manager
job_manager = JobManager()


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
            max-width: 900px;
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
        .btn-small {
            padding: 6px 12px;
            font-size: 12px;
        }
        .btn-danger {
            background: #dc3545;
            color: #fff;
        }
        .btn-danger:hover { background: #c82333; }

        /* Job Cards */
        .job-card {
            background: #0f0f23;
            border-radius: 6px;
            padding: 15px;
            margin-bottom: 10px;
            border-left: 4px solid #333;
        }
        .job-card.running { border-left-color: #00d4ff; }
        .job-card.completed { border-left-color: #28a745; }
        .job-card.failed { border-left-color: #dc3545; }
        .job-card.queued { border-left-color: #ffc107; }

        .job-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 8px;
        }
        .job-id {
            font-family: monospace;
            color: #888;
            font-size: 0.85em;
        }
        .job-status {
            padding: 3px 8px;
            border-radius: 3px;
            font-size: 0.75em;
            font-weight: bold;
            text-transform: uppercase;
        }
        .job-status.running { background: #1e3a5f; color: #00d4ff; }
        .job-status.completed { background: #1e5f3a; color: #28a745; }
        .job-status.failed { background: #5f1e1e; color: #dc3545; }
        .job-status.queued { background: #5f5f1e; color: #ffc107; }

        .job-description {
            font-size: 1em;
            margin-bottom: 8px;
        }
        .job-message {
            font-size: 0.9em;
            color: #aaa;
        }

        .progress-bar {
            height: 6px;
            background: #333;
            border-radius: 3px;
            margin-top: 10px;
            overflow: hidden;
        }
        .progress-bar-inner {
            height: 100%;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            transition: width 0.3s ease;
        }

        .step-indicator {
            display: flex;
            gap: 5px;
            margin-top: 10px;
            flex-wrap: wrap;
        }
        .step {
            padding: 3px 6px;
            border-radius: 3px;
            font-size: 0.7em;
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

        /* Logs */
        .job-logs {
            margin-top: 10px;
            max-height: 150px;
            overflow-y: auto;
            background: #0a0a15;
            border-radius: 4px;
            padding: 10px;
            font-family: monospace;
            font-size: 0.8em;
            color: #888;
        }
        .job-logs div {
            margin-bottom: 2px;
        }
        .log-toggle {
            color: #00d4ff;
            cursor: pointer;
            font-size: 0.85em;
            margin-top: 8px;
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

        .empty-state {
            text-align: center;
            color: #666;
            padding: 20px;
            font-style: italic;
        }

        .queue-count {
            background: #333;
            color: #aaa;
            padding: 2px 8px;
            border-radius: 10px;
            font-size: 0.8em;
            margin-left: 10px;
        }
    </style>
</head>
<body>
    <h1>PMV Creator</h1>
    <p class="subtitle">Generate beat-synchronized compilation videos from Stash markers</p>

    <!-- Current Job / Queue Status -->
    <div class="section" id="queueSection">
        <h2>Job Status <span class="queue-count" id="queueCount">0 queued</span></h2>
        <div id="currentJobDisplay"></div>
        <div id="queuedJobsDisplay"></div>
        <h3 style="color: #888; font-size: 0.9em; margin-top: 20px;">Recent Jobs</h3>
        <div id="historyDisplay"></div>
    </div>

    <form id="createForm">
        <div class="section">
            <h2>Create New PMV</h2>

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
            <button type="button" class="btn-secondary btn-small" onclick="refreshAudio()" style="margin-top: -5px;">Refresh List</button>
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

        <button type="submit" id="submitBtn">Add to Queue</button>
    </form>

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
                    // Add random option first
                    const randomOpt = document.createElement('option');
                    randomOpt.value = 'random';
                    randomOpt.textContent = '🎲 Random Track';
                    select.appendChild(randomOpt);

                    if (files.length === 0) {
                        // Keep just the random option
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
                    document.getElementById('audio').innerHTML = '<option value="random">🎲 Random Track</option>';
                });
        }
        refreshAudio();

        // Step order for progress tracking
        const stepOrder = ['queued', 'init', 'health_check', 'fetching_markers', 'importing', 'rendering', 'copying', 'done'];

        function renderStepIndicator(currentStep) {
            const currentIndex = stepOrder.indexOf(currentStep);
            return stepOrder.slice(1).map((step, idx) => {
                let cls = 'step';
                if (idx < currentIndex - 1) cls += ' done';
                else if (idx === currentIndex - 1) cls += ' active';
                return `<span class="${cls}">${step}</span>`;
            }).join('');
        }

        function renderJobCard(job, showLogs = false) {
            const logsHtml = showLogs && job.logs && job.logs.length > 0
                ? `<div class="job-logs">${job.logs.map(l => `<div>${escapeHtml(l)}</div>`).join('')}</div>`
                : '';

            const logToggle = job.logs && job.logs.length > 0 && job.status === 'running'
                ? `<div class="log-toggle" onclick="toggleLogs('${job.id}')">Show logs (${job.logs.length})</div>`
                : '';

            const cancelBtn = job.status === 'queued'
                ? `<button class="btn-secondary btn-small btn-danger" onclick="cancelJob('${job.id}')">Cancel</button>`
                : '';

            const progressBar = job.status === 'running'
                ? `<div class="progress-bar"><div class="progress-bar-inner" style="width: ${job.progress}%"></div></div>
                   <div class="step-indicator">${renderStepIndicator(job.step)}</div>`
                : '';

            return `
                <div class="job-card ${job.status}">
                    <div class="job-header">
                        <span class="job-id">#${job.id}</span>
                        <span class="job-status ${job.status}">${job.status}</span>
                    </div>
                    <div class="job-description">${escapeHtml(job.description)}</div>
                    <div class="job-message">${escapeHtml(job.message)}</div>
                    ${progressBar}
                    ${logToggle}
                    ${logsHtml}
                    ${cancelBtn}
                </div>
            `;
        }

        function escapeHtml(text) {
            if (!text) return '';
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }

        let showLogsForJob = null;

        function toggleLogs(jobId) {
            showLogsForJob = showLogsForJob === jobId ? null : jobId;
            pollQueue();
        }

        function cancelJob(jobId) {
            fetch(`/api/job/${jobId}`, { method: 'DELETE' })
                .then(r => r.json())
                .then(result => {
                    if (!result.success) {
                        alert('Could not cancel job: ' + (result.error || 'Unknown error'));
                    }
                    pollQueue();
                });
        }

        function pollQueue() {
            fetch('/api/queue')
                .then(r => r.json())
                .then(data => {
                    const currentDiv = document.getElementById('currentJobDisplay');
                    const queueDiv = document.getElementById('queuedJobsDisplay');
                    const historyDiv = document.getElementById('historyDisplay');
                    const countSpan = document.getElementById('queueCount');

                    // Update queue count
                    const queueLen = data.queue ? data.queue.length : 0;
                    countSpan.textContent = queueLen + ' queued';

                    // Current job
                    if (data.current) {
                        currentDiv.innerHTML = renderJobCard(data.current, showLogsForJob === data.current.id);
                    } else {
                        currentDiv.innerHTML = '<div class="empty-state">No job running</div>';
                    }

                    // Queued jobs
                    if (data.queue && data.queue.length > 0) {
                        queueDiv.innerHTML = '<h4 style="color: #ffc107; margin: 15px 0 10px 0; font-size: 0.9em;">Pending</h4>' +
                            data.queue.map(j => renderJobCard(j)).join('');
                    } else {
                        queueDiv.innerHTML = '';
                    }

                    // History
                    if (data.history && data.history.length > 0) {
                        historyDiv.innerHTML = data.history.map(j => renderJobCard(j)).join('');
                    } else {
                        historyDiv.innerHTML = '<div class="empty-state">No recent jobs</div>';
                    }

                    // Continue polling if there's activity
                    const hasActivity = data.current || (data.queue && data.queue.length > 0);
                    setTimeout(pollQueue, hasActivity ? 2000 : 5000);
                })
                .catch(e => {
                    console.error('Poll error:', e);
                    setTimeout(pollQueue, 5000);
                });
        }

        // Form submission
        document.getElementById('createForm').addEventListener('submit', function(e) {
            e.preventDefault();

            const filterType = document.querySelector('input[name="filterType"]:checked').value;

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
                    // Clear form inputs
                    document.getElementById('performer').value = '';
                    document.getElementById('studio').value = '';
                    document.getElementById('search').value = '';
                    document.getElementById('tags').value = '';
                    pollQueue();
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

        // Initial poll
        pollQueue();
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
    """Legacy status endpoint for backwards compatibility."""
    status = job_manager.get_status()

    if status["current"]:
        job = status["current"]
        return jsonify({
            "status": job["status"],
            "message": job["message"],
            "progress": job["progress"],
            "step": job["step"],
            "result": job["result"],
        })
    elif status["queue"]:
        return jsonify({
            "status": "queued",
            "message": f"{len(status['queue'])} job(s) in queue",
            "progress": 0,
            "step": "queued",
            "result": None,
        })
    else:
        return jsonify({
            "status": "idle",
            "message": "",
            "progress": 0,
            "step": "idle",
            "result": None,
        })


@app.route("/api/queue")
def api_queue():
    """Get full queue status including current job, pending, and history."""
    return jsonify(job_manager.get_status())


@app.route("/api/job/<job_id>")
def api_job(job_id):
    """Get status of a specific job."""
    job = job_manager.get_job(job_id)
    if job:
        return jsonify(job.to_dict())
    return jsonify({"error": "Job not found"}), 404


@app.route("/api/job/<job_id>", methods=["DELETE"])
def api_cancel_job(job_id):
    """Cancel a queued job."""
    if job_manager.cancel_job(job_id):
        return jsonify({"success": True})
    return jsonify({"error": "Job not found or already running"}), 400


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
    """Add a new job to the queue."""
    import random as rand_module

    data = request.json
    settings = load_settings()

    # Parse tags
    tags_input = data.get("tags", "")
    if isinstance(tags_input, list):
        tags = [t.strip() for t in tags_input if isinstance(t, str) and t.strip()]
    elif isinstance(tags_input, str):
        tags = [t.strip() for t in tags_input.split(",") if t.strip()]
    else:
        tags = []

    # Handle audio path - supports "random" to pick a random track
    audio_path = data.get("audio", "")
    audio_dir = settings.get("audio_tracks_dir", "")

    # If empty or "random", pick a random audio file
    if not audio_path or audio_path.lower() == "random":
        audio_files = get_audio_files(audio_dir)
        if audio_files:
            chosen = rand_module.choice(audio_files)
            audio_path = chosen["path"]
        else:
            return jsonify({"error": "No audio files found in audio directory"}), 400
    elif not Path(audio_path).is_absolute():
        # Try to resolve relative path
        if audio_dir:
            full_path = Path(audio_dir) / audio_path
            if full_path.exists():
                audio_path = str(full_path)
            else:
                # Search for it
                for f in Path(audio_dir).rglob("*"):
                    if f.name == audio_path or str(f.relative_to(audio_dir)) == audio_path:
                        audio_path = str(f)
                        break

    # Validate audio file exists
    if not Path(audio_path).exists():
        return jsonify({"error": f"Audio file not found: {audio_path}"}), 400

    # Build job params
    params = {
        "performer": (data.get("performer") or "").strip() or None,
        "studio": (data.get("studio") or "").strip() or None,
        "search": (data.get("search") or "").strip() or None,
        "tags": tags,
        "audio": audio_path,
        "clip_count": data.get("clipCount"),
        "output_dir": (data.get("outputDir") or "").strip() or settings.get("output_dir", ""),
    }

    job = job_manager.add_job(params)
    return jsonify({"success": True, "job_id": job.id})


def main():
    """Run the web server."""
    import argparse

    parser = argparse.ArgumentParser(description="PMV Creator Web Interface")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--port", type=int, default=5889, help="Port to bind to")
    args = parser.parse_args()

    print(f"Starting PMV Creator web interface at http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
