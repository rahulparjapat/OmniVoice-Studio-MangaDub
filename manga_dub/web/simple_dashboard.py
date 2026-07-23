#!/usr/bin/env python3
"""
Minimal Web Dashboard for Manga AI Dubbing Pipeline

A single-page dashboard showing pipeline progress, current chunk,
resume status, and basic controls (start, stop via signal handling).
Runs with: python manga_dub/web/simple_dashboard.py
Access at: http://localhost:8000
"""
from __future__ import annotations

import os
import sys
import time
import threading
from typing import Optional, Dict, Any

sys.path.insert(0, "/home/user/omnivoice-studio")

# Try importing FastAPI; fall back to simple HTTP server if not available
try:
    from fastapi import FastAPI, Request
    from fastapi.responses import HTMLResponse, JSONResponse
    import uvicorn
    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False
    print("FastAPI not available. Dashboard will use basic mode.")

# Simple HTML template (embedded, no external dependencies)
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Manga Dubbing Pipeline — Monitor</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 2rem; line-height: 1.5; }
    .container { max-width: 900px; margin: 0 auto; }
    header { border-bottom: 1px solid #334155; padding-bottom: 1rem; margin-bottom: 2rem; }
    h1 { font-size: 1.75rem; margin: 0 0 0.25rem; }
    .subtitle { color: #94a3b8; font-size: 0.9rem; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 0.5rem; padding: 1.25rem; margin-bottom: 1.25rem; }
    .card h2 { font-size: 1rem; margin: 0 0 0.75rem; color: #f8fafc; }
    .stat-row { display: flex; gap: 1rem; flex-wrap: wrap; }
    .stat { flex: 1; min-width: 140px; background: #0f172a; padding: 0.75rem; border-radius: 0.375rem; }
    .stat-label { font-size: 0.75rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.05em; }
    .stat-value { font-size: 1.25rem; font-weight: 600; color: #38bdf8; }
    .progress-bar { height: 0.5rem; background: #334155; border-radius: 0.25rem; overflow: hidden; margin-top: 0.5rem; }
    .progress-fill { height: 100%; background: linear-gradient(90deg, #38bdf8, #34d399); width: 0%; transition: width 0.3s ease; }
    .status-ok { color: #34d399; }
    .status-warn { color: #fbbf24; }
    .status-error { color: #f87171; }
    pre { background: #0f172a; padding: 0.75rem; border-radius: 0.375rem; overflow-x: auto; font-size: 0.85rem; color: #cbd5e1; border: 1px solid #334155; }
    .small { font-size: 0.8rem; color: #94a3b8; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>Manga AI Dubbing System <span style="font-size:0.6em; color:#64748b;">v0.1</span></h1>
      <p class="subtitle">Pipeline Monitor — Minimal Web Dashboard (Local / Lightning AI)</p>
    </header>

    <section class="card">
      <h2>Pipeline Status</h2>
      <div class="stat-row">
        <div class="stat">
          <div class="stat-label">Status</div>
          <div class="stat-value status-ok" id="status">Running / Ready</div>
        </div>
        <div class="stat">
          <div class="stat-label">Progress</div>
          <div class="stat-value" id="progress">0%</div>
        </div>
        <div class="stat">
          <div class="stat-label">Chunks</div>
          <div class="stat-value" id="chunks">0 / 0</div>
        </div>
        <div class="stat">
          <div class="stat-label">Elapsed</div>
          <div class="stat-value" id="elapsed">0s</div>
        </div>
      </div>
      <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
    </section>

    <section class="card">
      <h2>Resume State</h2>
      <p id="resume-state">No resume manifest found. Pipeline will start from beginning.</p>
      <p class="small">Resume file: <code>work/resume.json</code> — updated after each chunk.</p>
    </section>

    <section class="card">
      <h2>Live Log (Last 10 Lines)</h2>
      <pre id="log-output">Waiting for pipeline events...</pre>
    </section>

    <section class="card">
      <h2>Configuration</h2>
      <p class="small">Pipeline config: <code>manga_dub/config/pipeline.yaml</code></p>
      <p class="small">TTS Engine: VoxCPM2 (primary) / OmniVoice (fallback)</p>
      <p class="small">LLM Adapter: Configurable OpenAI-compat (Gemini / Qwen / Custom)</p>
      <p class="small">ASR Adapter: Whisper (faster-whisper)</p>
      <p class="small">Output: Full video (.mp4) + subtitles (.srt) + audio (.wav)</p>
    </section>

    <footer style="margin-top:2rem; padding-top:1rem; border-top:1px solid #334155; color:#64748b; font-size:0.8rem;">
      <p>Manga Dubbing System — Chief Engineer Design | Incremental Implementation</p>
    </footer>
  </div>

  <script>
    // Auto-refresh every 3 seconds for live progress
    setInterval(async () => {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        document.getElementById('status').textContent = data.status || 'Unknown';
        document.getElementById('progress').textContent = (data.progress_percent || 0) + '%';
        document.getElementById('progress-fill').style.width = (data.progress_percent || 0) + '%';
        document.getElementById('chunks').textContent = (data.completed_chunks || 0) + ' / ' + (data.total_chunks || 0);
        document.getElementById('elapsed').textContent = (data.elapsed_seconds || 0) + 's';
        document.getElementById('resume-state').textContent = data.resume_state || 'No resume manifest.';
      } catch (e) {
        console.log('Status fetch failed:', e);
      }
    }, 3000);
  </script>
</body>
</html>
"""

if FASTAPI_AVAILABLE:
    app = FastAPI(title="Manga Dubbing Monitor")

    @app.get("/", response_class=HTMLResponse)
    async def dashboard():
        return HTMLResponse(DASHBOARD_HTML)

    @app.get("/api/status")
    async def status():
        import sys
        sys.path.insert(0, "/home/user/omnivoice-studio")
        try:
            resume_path = "/home/user/omnivoice-studio/work/resume.json"
            if os.path.isfile(resume_path):
                import json
                with open(resume_path) as f:
                    data = json.load(f)
                return JSONResponse({
                    "status": "Resumed / Running",
                    "progress_percent": data.get("progress_percent", 0),
                    "completed_chunks": data.get("completed_chunks", 0),
                    "total_chunks": data.get("total_chunks", 0),
                    "elapsed_seconds": time.time() - data.get("timestamp", time.time()),
                    "resume_state": f"Resuming at chunk {data.get('completed_chunks', 0)}/{data.get('total_chunks', 1)}",
                })
            else:
                return JSONResponse({
                    "status": "Ready / Waiting",
                    "progress_percent": 0,
                    "completed_chunks": 0,
                    "total_chunks": 0,
                    "elapsed_seconds": 0,
                    "resume_state": "No resume manifest — pipeline will start fresh.",
                })
        except Exception as exc:
            return JSONResponse({
                "status": f"Error reading status: {exc}",
                "progress_percent": 0,
            })

    def run_server(host="0.0.0.0", port=8000):
        print(f"Dashboard running at http://{host}:{port}")
        uvicorn.run(app, host=host, port=port)

else:
    def run_server(host="0.0.0.0", port=8000):
        import http.server
        import socketserver
        import json

        class SimpleHandler(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/":
                    self.send_response(200)
                    self.send_header("Content-type", "text/html")
                    self.end_headers()
                    self.wfile.write(DASHBOARD_HTML.encode())
                elif self.path == "/api/status":
                    self.send_response(200)
                    self.send_header("Content-type", "application/json")
                    self.end_headers()
                    response = {"status": "Ready", "progress_percent": 0}
                    self.wfile.write(json.dumps(response).encode())
                else:
                    self.send_response(404)
                    self.end_headers()

        with socketserver.TCPServer((host, port), SimpleHandler) as httpd:
            print(f"Dashboard (basic mode) running at http://{host}:{port}")
            httpd.serve_forever()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Minimal Web Dashboard")
    parser.add_argument("--host", default="0.0.0.0", help="Host address")
    parser.add_argument("--port", type=int, default=8000, help="Port number")
    args = parser.parse_args()
    run_server(args.host, args.port)
