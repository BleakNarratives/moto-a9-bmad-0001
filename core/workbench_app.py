import os
import sys
import argparse
import time
import resource
import json
import sqlite3
import urllib.parse
from http.server import HTTPServer, SimpleHTTPRequestHandler

from core.state_io import StateIO
from core.scanner import CodebaseScanner
from core.indexer import CodebaseIndexer
from core.write_gate import WriteGate

HTML_UI = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Local Codebase Workbench V1</title>
    <style>
        :root {
            --bg-dark: #0f172a;
            --bg-card: #1e293b;
            --border: #334155;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --accent: #3b82f6;
            --success: #22c55e;
            --code-bg: #090d16;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: ui-sans-serif, system-ui, sans-serif; }
        body { background-color: var(--bg-dark); color: var(--text-main); display: flex; height: 100vh; overflow: hidden; }
        sidebar { width: 400px; background: var(--bg-card); border-right: 1px solid var(--border); display: flex; flex-direction: column; height: 100vh; }
        .sidebar-header { padding: 16px; border-bottom: 1px solid var(--border); }
        .sidebar-header h1 { font-size: 1.1rem; font-weight: 700; }
        .search-box { padding: 12px 16px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 8px; }
        .search-box input, .search-box select { background: var(--code-bg); border: 1px solid var(--border); color: var(--text-main); padding: 8px 12px; border-radius: 6px; font-size: 0.9rem; width: 100%; }
        .file-list { flex: 1; overflow-y: auto; padding: 8px; }
        .file-item { padding: 8px 12px; border-radius: 6px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; font-size: 0.85rem; margin-bottom: 2px; }
        .file-item:hover { background: rgba(59, 130, 246, 0.1); }
        .file-item.active { background: var(--accent); color: white; }
        .file-path { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
        .file-meta { font-size: 0.75rem; color: var(--text-muted); margin-left: 8px; }
        .file-item.active .file-meta { color: #e2e8f0; }
        main { flex: 1; display: flex; flex-direction: column; height: 100vh; background: var(--bg-dark); }
        header { padding: 16px 24px; background: var(--bg-card); border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
        .stats-summary { display: flex; gap: 16px; font-size: 0.85rem; color: var(--text-muted); }
        .stats-summary span { color: var(--text-main); font-weight: 600; }
        .tabs { display: flex; gap: 8px; background: var(--bg-dark); padding: 8px 24px; border-bottom: 1px solid var(--border); }
        .tab-btn { background: none; border: none; color: var(--text-muted); padding: 6px 12px; font-size: 0.85rem; cursor: pointer; border-radius: 4px; font-weight: 500; }
        .tab-btn.active { background: var(--bg-card); color: var(--text-main); border: 1px solid var(--border); }
        .content-pane { flex: 1; overflow: hidden; display: flex; flex-direction: column; position: relative; }
        .pane-view { position: absolute; top: 0; left: 0; width: 100%; height: 100%; display: none; flex-direction: column; padding: 20px; overflow-y: auto; }
        .pane-view.active { display: flex; }
        .inspector-meta { background: var(--bg-card); border: 1px solid var(--border); padding: 12px 16px; border-radius: 8px; margin-bottom: 16px; display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; font-size: 0.85rem; }
        .meta-item label { color: var(--text-muted); display: block; font-size: 0.75rem; margin-bottom: 2px; }
        .code-container { flex: 1; background: var(--code-bg); border: 1px solid var(--border); border-radius: 8px; overflow: auto; padding: 16px; font-family: monospace; font-size: 0.85rem; line-height: 1.5; white-space: pre; }
        table { width: 100%; border-collapse: collapse; font-size: 0.85rem; background: var(--bg-card); border-radius: 8px; overflow: hidden; border: 1px solid var(--border); }
        th, td { padding: 10px 14px; text-align: left; border-bottom: 1px solid var(--border); }
        th { background: rgba(255,255,255,0.03); color: var(--text-muted); font-weight: 600; }
    </style>
</head>
<body>
    <sidebar>
        <div class="sidebar-header"><h1>🛡️ Codebase Workbench V1</h1></div>
        <div class="search-box">
            <input type="text" id="searchInput" placeholder="Search files by path..." oninput="debounceSearch()">
            <select id="extFilter" onchange="loadFiles()">
                <option value="">All Extensions</option>
                <option value=".py">.py</option>
                <option value=".md">.md</option>
                <option value=".json">.json</option>
                <option value=".html">.html</option>
            </select>
        </div>
        <div class="file-list" id="fileList"><div style="padding: 20px; text-align: center; color: var(--text-muted);">Loading files...</div></div>
    </sidebar>
    <main>
        <header>
            <div id="currentFileTitle" style="font-weight: 600; font-size: 0.95rem;">Select a file to inspect</div>
            <div class="stats-summary"><div>Files: <span id="statFiles">0</span></div></div>
        </header>
        <div class="tabs">
            <button class="tab-btn active" onclick="switchTab('inspector')">File Inspector</button>
            <button class="tab-btn" onclick="switchTab('provenance')">Write-Gate Audit Log</button>
        </div>
        <div class="content-pane">
            <div id="pane-inspector" class="pane-view active">
                <div class="inspector-meta" id="inspectorMeta" style="display:none;">
                    <div class="meta-item"><label>File Path</label><span id="metaPath">-</span></div>
                    <div class="meta-item"><label>Size</label><span id="metaSize">-</span></div>
                    <div class="meta-item"><label>Last Modified</label><span id="metaMtime">-</span></div>
                    <div class="meta-item"><label>SHA-256 Hash</label><span id="metaSha" style="word-break: break-all; font-family: monospace;">-</span></div>
                </div>
                <div class="code-container" id="codeContainer">Select a file from the sidebar.</div>
            </div>
            <div id="pane-provenance" class="pane-view">
                <table>
                    <thead><tr><th>Timestamp</th><th>Event Type</th><th>Details</th></tr></thead>
                    <tbody id="provenanceTable"><tr><td colspan="3" style="text-align: center; color: var(--text-muted);">Loading audit log...</td></tr></tbody>
                </table>
            </div>
        </div>
    </main>
    <script>
        let searchTimeout = null;
        function switchTab(tabName) {
            document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('.pane-view').forEach(p => p.classList.remove('active'));
            event.target.classList.add('active');
            document.getElementById('pane-' + tabName).classList.add('active');
            if(tabName === 'provenance') loadProvenance();
        }
        async function loadSummary() {
            try {
                let res = await fetch('/api/summary');
                let data = await res.json();
                document.getElementById('statFiles').innerText = data.file_count || 0;
            } catch(e) {}
        }
        async function loadFiles() {
            let q = document.getElementById('searchInput').value;
            let ext = document.getElementById('extFilter').value;
            try {
                let res = await fetch(`/api/files?q=${encodeURIComponent(q)}&ext=${encodeURIComponent(ext)}`);
                let files = await res.json();
                let listEl = document.getElementById('fileList');
                listEl.innerHTML = files.length ? '' : '<div style="padding: 20px; text-align: center; color: var(--text-muted);">No files found</div>';
                files.forEach(f => {
                    let div = document.createElement('div');
                    div.className = 'file-item';
                    div.onclick = () => selectFile(f.path, div);
                    div.innerHTML = `<span class="file-path" title="${f.path}">${f.path}</span><span class="file-meta">${(f.size/1024).toFixed(1)} KB</span>`;
                    listEl.appendChild(div);
                });
            } catch(e) {}
        }
        function debounceSearch() {
            clearTimeout(searchTimeout);
            searchTimeout = setTimeout(loadFiles, 200);
        }
        async function selectFile(path, el) {
            document.querySelectorAll('.file-item').forEach(i => i.classList.remove('active'));
            if(el) el.classList.add('active');
            document.getElementById('currentFileTitle').innerText = path;
            try {
                let res = await fetch(`/api/file?path=${encodeURIComponent(path)}`);
                let data = await res.json();
                if(data.error) {
                    document.getElementById('inspectorMeta').style.display = 'none';
                    document.getElementById('codeContainer').innerText = 'Error: ' + data.error;
                    return;
                }
                document.getElementById('inspectorMeta').style.display = 'grid';
                document.getElementById('metaPath').innerText = data.path;
                document.getElementById('metaSize').innerText = data.size + ' bytes';
                document.getElementById('metaMtime').innerText = new Date(data.mtime * 1000).toLocaleString();
                document.getElementById('metaSha').innerText = data.sha256 || 'Not computed';
                document.getElementById('codeContainer').innerText = data.content;
            } catch(e) {
                document.getElementById('codeContainer').innerText = 'Failed to load file.';
            }
        }
        async function loadProvenance() {
            try {
                let res = await fetch('/api/provenance');
                let events = await res.json();
                let tbody = document.getElementById('provenanceTable');
                tbody.innerHTML = events.length ? '' : '<tr><td colspan="3" style="text-align: center; color: var(--text-muted);">No events</td></tr>';
                events.reverse().forEach(ev => {
                    let tr = document.createElement('tr');
                    tr.innerHTML = `<td>${ev.timestamp || '-'}</td><td><strong>${ev.type || '-'}</strong></td><td style="font-family: monospace; font-size: 0.8rem;">${JSON.stringify(ev.data || ev)}</td>`;
                    tbody.appendChild(tr);
                });
            } catch(e) {}
        }
        loadSummary();
        loadFiles();
    </script>
</body>
</html>
"""

class WorkbenchApp:
    def __init__(self, base_dir="."):
        self.base_dir = os.path.abspath(base_dir)
        self.state_io = StateIO(base_dir)
        self.scanner = CodebaseScanner([base_dir], self.state_io)
        self.indexer = CodebaseIndexer(self.state_io)
        self.write_gate = WriteGate(self.state_io)

    def cmd_scan(self):
        files, coverage = self.scanner.scan_roots()
        print(f"Scan complete. Found {len(files)} files.")
        return files

    def cmd_index(self):
        files, _ = self.scanner.scan_roots()
        indexed = self.indexer.index_files(files)
        print(f"Indexing complete. Indexed records: {len(indexed)}")
        return indexed

    def cmd_status(self):
        coverage = self.state_io.load_state("coverage_report")
        scanned = self.state_io.load_state("scanned_files")
        print("--- Local Codebase Workbench Status ---")
        print(f"Base Directory: {self.base_dir}")
        print(f"Total Scanned Files: {len(scanned) if scanned else 0}")

    def _get_db_connection(self):
        db_path = self.state_io.state_db
        if not os.path.exists(db_path):
            return None
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def cmd_serve(self, port=8080):
        app_instance = self
        class WorkbenchHTTPHandler(SimpleHTTPRequestHandler):
            def do_GET(self):
                parsed_url = urllib.parse.urlparse(self.path)
                path = parsed_url.path
                query = urllib.parse.parse_qs(parsed_url.query)

                if path == "/":
                    self.send_response(200)
                    self.send_header("Content-type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(HTML_UI.encode("utf-8"))

                elif path == "/api/summary":
                    self.send_response(200)
                    self.send_header("Content-type", "application/json")
                    self.end_headers()
                    conn = app_instance._get_db_connection()
                    file_count = 0
                    if conn:
                        try:
                            row = conn.execute("SELECT COUNT(*) FROM files").fetchone()
                            if row: file_count = row[0]
                        except Exception:
                            pass
                        finally:
                            conn.close()
                    data = {"base_dir": app_instance.base_dir, "file_count": file_count}
                    self.wfile.write(json.dumps(data).encode("utf-8"))

                elif path == "/api/files":
                    self.send_response(200)
                    self.send_header("Content-type", "application/json")
                    self.end_headers()
                    q = query.get("q", [""])[0].strip()
                    ext = query.get("ext", [""])[0].strip()

                    conn = app_instance._get_db_connection()
                    files = []
                    if conn:
                        try:
                            sql = "SELECT path, root, git_repo, size, mtime, sha256 FROM files WHERE 1=1"
                            params = []
                            if q:
                                sql += " AND path LIKE ?"
                                params.append(f"%{q}%")
                            if ext:
                                sql += " AND path LIKE ?"
                                params.append(f"%{ext}")
                            sql += " ORDER BY path LIMIT 200"
                            for r in conn.execute(sql, params).fetchall():
                                files.append(dict(r))
                        except Exception:
                            pass
                        finally:
                            conn.close()
                    self.wfile.write(json.dumps(files).encode("utf-8"))

                elif path == "/api/file":
                    fpath = query.get("path", [""])[0]
                    abs_path = os.path.abspath(fpath)
                    if not abs_path.startswith(app_instance.base_dir) or not os.path.exists(abs_path) or os.path.isdir(abs_path):
                        self.send_response(403)
                        self.send_header("Content-type", "application/json")
                        self.end_headers()
                        self.wfile.write(json.dumps({"error": "Access denied or not found"}).encode("utf-8"))
                        return

                    try:
                        stat = os.stat(abs_path)
                        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                            content = f.read()
                        sha256 = None
                        conn = app_instance._get_db_connection()
                        if conn:
                            try:
                                row = conn.execute("SELECT sha256 FROM files WHERE path=?", (abs_path,)).fetchone()
                                if row: sha256 = row[0]
                            except Exception:
                                pass
                            finally:
                                conn.close()

                        self.send_response(200)
                        self.send_header("Content-type", "application/json")
                        self.end_headers()
                        res_data = {"path": abs_path, "size": stat.st_size, "mtime": stat.st_mtime, "sha256": sha256, "content": content}
                        self.wfile.write(json.dumps(res_data).encode("utf-8"))
                    except Exception as e:
                        self.send_response(500)
                        self.send_header("Content-type", "application/json")
                        self.end_headers()
                        self.wfile.write(json.dumps({"error": str(e)}).encode("utf-8"))

                elif path == "/api/provenance":
                    self.send_response(200)
                    self.send_header("Content-type", "application/json")
                    self.end_headers()
                    events = []
                    log_path = app_instance.state_io.event_log
                    if os.path.exists(log_path):
                        try:
                            with open(log_path, "r", encoding="utf-8") as f:
                                for line in f:
                                    if line.strip():
                                        events.append(json.loads(line.strip()))
                        except Exception:
                            pass
                        
                    self.wfile.write(json.dumps(events[-100:]).encode("utf-8"))

                else:
                    self.send_response(404)
                    self.end_headers()

        server_address = ("127.0.0.1", port)
        httpd = HTTPServer(server_address, WorkbenchHTTPHandler)
        print(f"Starting loopback-only read-only browser UI at http://127.0.0.1:{port} (AD-8)...")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down server.")

    def cmd_benchmark(self):
        start_time = time.perf_counter_ns()
        files, _ = self.scanner.scan_roots()
        self.indexer.index_files(files)
        duration_ms = (time.perf_counter_ns() - start_time) / 1_000_000
        max_rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(f"Duration: {duration_ms:.3f} ms | Peak Memory: {max_rss_kb} KB")

def main():
    parser = argparse.ArgumentParser(description="Local Codebase Workbench CLI")
    parser.add_argument("command", choices=["scan", "index", "status", "serve", "benchmark"], help="Command to run")
    parser.add_argument("--port", type=int, default=8080, help="Port for serve (default 8080)")
    parser.add_argument("--dir", type=str, default=".", help="Base directory")
    args = parser.parse_args()

    app = WorkbenchApp(args.dir)
    if args.command == "scan": app.cmd_scan()
    elif args.command == "index": app.cmd_index()
    elif args.command == "status": app.cmd_status()
    elif args.command == "serve": app.cmd_serve(args.port)
    elif args.command == "benchmark": app.cmd_benchmark()

if __name__ == "__main__":
    main()
