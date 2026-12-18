from __future__ import annotations

import os
import re
import subprocess
import time
from typing import Any

from PySide6.QtCore import QThread, Signal

from .core import VideoInfo, build_optimized_ffmpeg_command


class ExportWorker(QThread):
    """Optimized export worker with fast FFmpeg progress parsing."""

    progress = Signal(int, int, str, float)
    log = Signal(str)
    completed = Signal(bool, str)

    # Regex for FFmpeg pipe progress: out_time_us=12345678
    _TIME_RE = re.compile(r"^out_time_us=(\d+)", re.MULTILINE)

    def __init__(self, jobs: list[dict[str, Any]], ffmpeg_path: str, settings: dict[str, Any]):
        super().__init__()
        self.jobs = jobs
        self.ffmpeg_path = ffmpeg_path
        self.settings = settings
        self._cancel_requested = False
        self._process: subprocess.Popen | None = None

    def cancel(self) -> None:
        self._cancel_requested = True
        process = self._process
        if process and process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass

    def _parse_progress(self, line: str, duration: float) -> float:
        """Extract progress percentage from an FFmpeg progress line."""
        match = self._TIME_RE.match(line)
        if match:
            elapsed_us = int(match.group(1))
            elapsed_s = elapsed_us / 1_000_000
            return max(0.0, min(100.0, elapsed_s / max(duration, 0.001) * 100))
        return -1.0

    def run(self) -> None:
        errors: list[str] = []
        total = len(self.jobs)
        cancelled = False
        last_progress: float = -1.0

        for index, job in enumerate(self.jobs):
            if self._cancel_requested:
                cancelled = True
                break

            source = job["source"]
            replacement = job["replacement"]
            output = job["output"]
            info: VideoInfo = job["info"]
            job_settings = job.get("settings", self.settings)

            self.log.emit(f"({index + 1}/{total}) شروع: {source}")

            command = build_optimized_ffmpeg_command(
                self.ffmpeg_path, source, replacement, output, info, job_settings
            )

            try:
                # Use optimized process startup with inherited handles for speed
                startupinfo = None
                if hasattr(subprocess, "STARTUPINFO"):
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    startupinfo = si

                self._process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    startupinfo=startupinfo,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )

                assert self._process.stdout is not None
                last_progress = -1.0

                while True:
                    if self._cancel_requested and self._process.poll() is None:
                        self._process.terminate()

                    line = self._process.stdout.readline()
                    if line:
                        pct = self._parse_progress(line.strip(), info.duration)
                        if pct >= 0.0 and pct - last_progress >= 1.0:
                            last_progress = pct
                            self.progress.emit(index, total, source, pct)
                    elif self._process.poll() is not None:
                        break
                    else:
                        time.sleep(0.03)

                return_code = self._process.wait()
                self._process = None

                if self._cancel_requested:
                    self._cleanup_output(output)
                    cancelled = True
                    break

                if return_code != 0:
                    stderr_text = self._read_stderr()
                    error_msg = stderr_text.strip() or f"FFmpeg exit code {return_code}"
                    errors.append(f"{source}: {error_msg}")
                    self.log.emit(f"✗ خطا: {source}")
                    self._cleanup_output(output)
                else:
                    self.progress.emit(index + 1, total, source, 100.0)
                    self.log.emit(f"✓ ذخیره شد: {output}")

            except Exception as exc:
                self._cleanup_output(output)
                errors.append(f"{source}: {exc}")
                self.log.emit(f"✗ خطا: {source} — {exc}")
            finally:
                self._process = None
                last_progress = -1.0

        if cancelled:
            self.completed.emit(False, "خروجی‌گیری لغو شد.")
        elif errors:
            self.completed.emit(
                False,
                f"در {len(errors)} فایل خطا رخ داد:\n\n" + "\n".join(errors),
            )
        else:
            self.completed.emit(True, f"خروجی‌گیری {total} ویدیو با موفقیت تمام شد ✓")

    def _read_stderr(self) -> str:
        if self._process and self._process.stderr:
            try:
                self._process.stderr.flush()
                return self._process.stderr.read()
            except Exception:
                pass
        return ""

    def _cleanup_output(self, output: str) -> None:
        if os.path.exists(output):
            try:
                os.remove(output)
            except OSError:
                pass
