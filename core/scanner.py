import os
import hashlib
from datetime import datetime

class CodebaseScanner:
    """
    Read-only multi-root traversal scanner complying with AD-1 (read-only multi-root scans)
    and AD-2 (symlink exclusion). Tracks explicit root coverage states (complete, partial, unavailable, failed).
    """
    def __init__(self, roots, state_io):
        self.roots = [os.path.abspath(r) for r in roots]
        self.state_io = state_io

    def scan_roots(self):
        coverage_report = {}
        all_files = []

        for root in self.roots:
            root_status = "complete"
            root_files = []
            if not os.path.exists(root) or not os.path.isdir(root):
                coverage_report[root] = "unavailable"
                self.state_io.log_event("scan_root_unavailable", {"root": root})
                continue

            try:
                for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                    # Strict symlink exclusion for directories (AD-2)
                    dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
                    
                    for filename in filenames:
                        full_path = os.path.join(dirpath, filename)
                        if os.path.islink(full_path):
                            continue  # Skip symlinked files
                        try:
                            stat = os.stat(full_path)
                            mtime = stat.st_mtime
                            size = stat.st_size
                            root_files.append({
                                "path": full_path,
                                "size": size,
                                "mtime": mtime,
                                "root": root
                            })
                        except (PermissionError, FileNotFoundError):
                            root_status = "partial"
                coverage_report[root] = root_status
                all_files.extend(root_files)
            except Exception as e:
                coverage_report[root] = "failed"
                self.state_io.log_event("scan_error", {"root": root, "error": str(e)})

        self.state_io.save_state("coverage_report", coverage_report)
        self.state_io.save_state("scanned_files", all_files)
        self.state_io.log_event("scan_completed", {"roots": self.roots, "file_count": len(all_files)})
        return all_files, coverage_report
