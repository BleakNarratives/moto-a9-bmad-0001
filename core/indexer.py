import os
import hashlib
import sqlite3
import json
from datetime import datetime

class CodebaseIndexer:
    """
    Computes SHA-256 hashes, tracks mtimes, discovers nearest .git root for grouping,
    stores indexed file records in SQLite (state.db), and projects JSONL atomically (AD-3, AD-4).
    """
    def __init__(self, state_io):
        self.state_io = state_io

    def compute_sha256(self, file_path, chunk_size=65536):
        sha256_hash = hashlib.sha256()
        try:
            with open(file_path, "rb") as f:
                for byte_block in f:
                    sha256_hash.update(byte_block)
            return sha256_hash.hexdigest()
        except (PermissionError, FileNotFoundError):
            return None

    def find_nearest_git_root(self, file_path):
        current = os.path.dirname(os.path.abspath(file_path))
        while True:
            if os.path.isdir(os.path.join(current, ".git")):
                return current
            parent = os.path.dirname(current)
            if parent == current:
                return None
            current = parent

    def index_files(self, scanned_files):
        indexed_records = []
        with sqlite3.connect(self.state_io.state_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    path TEXT PRIMARY KEY,
                    root TEXT,
                    git_repo TEXT,
                    size INTEGER,
                    mtime REAL,
                    sha256 TEXT,
                    indexed_at TEXT
                )
            """)

            for item in scanned_files:
                path = item["path"]
                mtime = item["mtime"]
                size = item["size"]
                root = item["root"]

                # Check if already indexed and mtime hasn't changed to optimize hashing
                cursor = conn.execute("SELECT mtime, sha256 FROM files WHERE path=?", (path,))
                row = cursor.fetchone()
                sha256 = None
                if row and row[0] == mtime:
                    sha256 = row[1]
                
                if not sha256:
                    sha256 = self.compute_sha256(path)

                git_repo = self.find_nearest_git_root(path)
                indexed_at = datetime.utcnow().isoformat()

                record = {
                    "path": path,
                    "root": root,
                    "git_repo": git_repo,
                    "size": size,
                    "mtime": mtime,
                    "sha256": sha256,
                    "indexed_at": indexed_at
                }
                indexed_records.append(record)

                conn.execute("""
                    INSERT OR REPLACE INTO files (path, root, git_repo, size, mtime, sha256, indexed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (path, root, git_repo, size, mtime, sha256, indexed_at))

        # Atomic JSONL projection (AD-4)
        jsonl_path = os.path.join(self.state_io.base_dir, "files_projection.jsonl")
        temp_jsonl = jsonl_path + ".tmp"
        try:
            with open(temp_jsonl, "w") as f:
                for record in indexed_records:
                    f.write(json.dumps(record) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_jsonl, jsonl_path)
        except Exception as e:
            if os.path.exists(temp_jsonl):
                os.remove(temp_jsonl)
            self.state_io.log_event("jsonl_projection_error", {"error": str(e)})

        self.state_io.log_event("indexing_completed", {"file_count": len(indexed_records)})
        return indexed_records
