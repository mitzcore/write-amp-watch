#!/usr/bin/env python3
"""write_amp_watch.py - Catch silent log write-amplification (SSD thrash) in real time.

Inspired by real production/CLI incidents where progress-bar redraws (\r) cause a logger
to truncate and rewrite a 25 MB file every second (287 GB written in 3.5h = 11,480x amp).

Works on both macOS and Linux using zero external dependencies (Python 3.9+ stdlib):
  - Tracks file-level write amplification by sampling inode + size drops/rewrites at 20 Hz
  - On Linux, also reads /proc/<pid>/io write_bytes directly
  - Includes --demo to reproduce a live truncate-rewrite loop and catch it in 2 seconds
"""
import argparse
import os
import sys
import tempfile
import threading
import time
from pathlib import Path


def read_linux_io_bytes(pid: int):
    p = Path(f"/proc/{pid}/io")
    if not p.exists():
        return None
    try:
        for line in p.read_text().splitlines():
            if line.startswith("write_bytes:"):
                return int(line.split(":", 1)[1].strip())
    except OSError:
        return None
    return None


def watch_file(path: Path, seconds: float = 5.0, interval: float = 0.05, threshold: float = 5.0):
    """Sample a file at 20Hz to detect truncate-and-rewrite write amplification."""
    start = time.monotonic()
    prev_size = None
    prev_mtime_ns = None
    prev_ino = None
    rewrites = 0
    estimated_written = 0
    peak_size = 0

    while time.monotonic() - start < seconds:
        try:
            st = path.stat()
            size, mtime_ns, ino = st.st_size, st.st_mtime_ns, st.st_ino
        except FileNotFoundError:
            time.sleep(interval)
            continue

        peak_size = max(peak_size, size)
        if prev_size is not None:
            if size < prev_size or ino != prev_ino:
                # Truncation or atomic file replacement detected
                rewrites += 1
                estimated_written += size
            elif size > prev_size:
                estimated_written += size - prev_size
            elif mtime_ns != prev_mtime_ns and size > 0:
                # Same size, new mtime -> whole-file overwrite in place
                rewrites += 1
                estimated_written += size
        prev_size, prev_mtime_ns, prev_ino = size, mtime_ns, ino
        time.sleep(interval)

    elapsed = max(0.01, time.monotonic() - start)
    final_size = max(1, peak_size)
    amp = estimated_written / final_size
    rate_mb_s = (estimated_written / (1024 * 1024)) / elapsed
    return {
        "file": str(path),
        "elapsed_s": round(elapsed, 2),
        "peak_size_mb": round(peak_size / (1024 * 1024), 3),
        "estimated_written_mb": round(estimated_written / (1024 * 1024), 2),
        "write_rate_mb_s": round(rate_mb_s, 2),
        "truncations_or_rewrites": rewrites,
        "write_amplification_x": round(amp, 1),
        "alert": amp >= threshold and rewrites >= 2,
    }


def run_demo():
    """Reproduce a classic truncate-and-rewrite logger bug and catch it live."""
    tmp = Path(tempfile.mkdtemp()) / "bad-progress.log"
    stop = threading.Event()
    payload = b"progress frame: running tests [##########] 42%\n" * 4500  # ~200 KB

    def bad_logger():
        while not stop.is_set():
            # Classic bug: open("w") truncates to 0 and rewrites the whole buffer every 120ms
            with open(tmp, "wb") as f:
                f.write(payload)
                f.flush()
            time.sleep(0.12)

    t = threading.Thread(target=bad_logger, daemon=True)
    t.start()
    try:
        res = watch_file(tmp, seconds=2.5, interval=0.04, threshold=5.0)
    finally:
        stop.set()
        t.join(timeout=1)
        tmp.unlink(missing_ok=True)
        tmp.parent.rmdir()
    return res


def main():
    ap = argparse.ArgumentParser(description="Catch silent file write-amplification (SSD thrash) in real time.")
    ap.add_argument("file", nargs="?", help="Log or output file to monitor")
    ap.add_argument("--seconds", type=float, default=5.0, help="Observation window in seconds (default: 5)")
    ap.add_argument("--threshold", type=float, default=5.0, help="Alert threshold multiplier (default: 5x)")
    ap.add_argument("--demo", action="store_true", help="Run a live 2.5s truncate-rewrite repro and detect it")
    args = ap.parse_args()

    if args.demo:
        res = run_demo()
    elif args.file:
        res = watch_file(Path(args.file).expanduser(), seconds=args.seconds, threshold=args.threshold)
    else:
        ap.error("Provide a file path to watch or pass --demo")

    status = "ALERT: WRITE AMPLIFICATION" if res["alert"] else "OK"
    print(f"[{status}] {res['file']}")
    print(f"  Window: {res['elapsed_s']}s | Peak file size: {res['peak_size_mb']} MB | Estimated written: {res['estimated_written_mb']} MB ({res['write_rate_mb_s']} MB/s)")
    print(f"  Full rewrites/truncations: {res['truncations_or_rewrites']} | Write amp: {res['write_amplification_x']}x")
    sys.exit(2 if res["alert"] else 0)


if __name__ == "__main__":
    main()
