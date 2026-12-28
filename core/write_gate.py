import os
import hashlib
import uuid
from datetime import datetime

class WriteGate:
    """
    Implements AD-5 (fail-closed SHA-256 + mtime verification) and AD-6 (same-dir atomic os.replace)
    for all write/mutation operations in the workbench.
    """
    def __init__(self, state_io):
        self.state_io = state_io

    def verify_provenance(self, file_path, expected_sha256, expected_mtime):
        if not os.path.exists(file_path):
            return expected_sha256 is None and expected_mtime is None

        try:
            stat = os.stat(file_path)
            current_mtime = stat.st_mtime
            
            if expected_mtime is not None and abs(current_mtime - expected_mtime) > 1e-3:
                return False

            hasher = hashlib.sha256()
            with open(file_path, "rb") as f:
                for block in f:
                    hasher.update(block)
            current_sha256 = hasher.hexdigest()

            return current_sha256 == expected_sha256
        except Exception:
            return False

    def safe_write(self, file_path, content, expected_sha256=None, expected_mtime=None):
        self.state_io.log_event("pre_mutation_attempt", {
            "path": file_path,
            "expected_sha256": expected_sha256,
            "expected_mtime": expected_mtime
        })

        if not self.verify_provenance(file_path, expected_sha256, expected_mtime):
            self.state_io.log_event("write_gate_rejected", {
                "path": file_path,
                "reason": "provenance_mismatch_or_conflict"
            })
            raise RuntimeError(f"WriteGate rejected mutation on {file_path}: Provenance mismatch or concurrent modification detected.")

        dir_name = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(dir_name, exist_ok=True)
        
        temp_filename = os.path.join(dir_name, f".tmp.{uuid.uuid4().hex}")
        
        try:
            if isinstance(content, str):
                mode = "w"
                encoding = "utf-8"
            else:
                mode = "wb"
                encoding = None

            with open(temp_filename, mode, encoding=encoding) as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())

            hasher = hashlib.sha256()
            with open(temp_filename, "rb") as f:
                for block in f:
                    hasher.update(block)
            written_sha256 = hasher.hexdigest()

            os.replace(temp_filename, file_path)
            
            stat = os.stat(file_path)
            final_mtime = stat.st_mtime

            self.state_io.log_event("mutation_applied_successfully", {
                "path": file_path,
                "sha256": written_sha256,
                "mtime": final_mtime
            })

            return True, written_sha256, final_mtime

        except Exception as e:
            if os.path.exists(temp_filename):
                try:
                    os.remove(temp_filename)
                except Exception:
                    pass
            self.state_io.log_event("mutation_failed", {"path": file_path, "error": str(e)})
            raise RuntimeError(f"Failed to safely write {file_path}: {e}")
