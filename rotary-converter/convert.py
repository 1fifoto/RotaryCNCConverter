#!/usr/bin/python3
from __future__ import annotations

import cgi
import cgitb
import csv
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

cgitb.enable()

MAX_UPLOAD_BYTES = 20_000_000
SCRIPT_DIR = Path(__file__).resolve().parent
CONVERTER_SCRIPT = SCRIPT_DIR / "convert_laguna_turner_to_asmbly_rotary.py"
TMP_ROOT = SCRIPT_DIR / "tmp"
LOG_PATH = SCRIPT_DIR / "conversion-log.csv"


def emit_text(status: str, message: str) -> None:
    print(f"Status: {status}")
    print("Content-Type: text/plain; charset=utf-8")
    print()
    print(message)


def fail(status: str, message: str) -> None:
    emit_text(status, message)
    raise SystemExit(0)


def client_ip() -> str:
    forwarded_for = os.environ.get("HTTP_X_FORWARDED_FOR", "").strip()

    if forwarded_for:
        return forwarded_for.split(",")[0].strip()

    return os.environ.get("REMOTE_ADDR", "").strip() or "unknown"


def append_conversion_log(
    original_name: str,
    stored_name: str,
    output_name: str,
    ip_address: str,
    status: str,
    message: str,
) -> None:
    is_new_file = not LOG_PATH.exists()

    with LOG_PATH.open("a", newline="", encoding="utf-8") as log_file:
        writer = csv.writer(log_file)

        if is_new_file:
            writer.writerow([
                "converted_at_utc",
                "ip_address",
                "original_upload_name",
                "stored_input_name",
                "download_output_name",
                "status",
                "message",
            ])

        writer.writerow([
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ip_address,
            original_name,
            stored_name,
            output_name,
            status,
            message,
        ])


def safe_stem(original_name: str) -> str:
    original_base = Path(original_name).name

    if not original_base.endswith(".NC"):
        raise RuntimeError("Only files whose names end exactly in .NC are accepted.")

    stem = original_base[:-3]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")

    if not stem:
        raise RuntimeError("The uploaded .NC filename does not contain a usable base name.")

    return stem


def receive_upload(upload: cgi.FieldStorage, input_path: Path) -> None:
    bytes_written = 0

    with input_path.open("wb") as output:
        while True:
            chunk = upload.file.read(1024 * 1024)

            if not chunk:
                break

            bytes_written += len(chunk)

            if bytes_written > MAX_UPLOAD_BYTES:
                raise RuntimeError("The uploaded file is too large.")

            output.write(chunk)

    if bytes_written == 0:
        raise RuntimeError("The uploaded file is empty.")


def run_converter(job_dir: Path, stem: str, output_path: Path) -> None:
    if not CONVERTER_SCRIPT.is_file():
        raise RuntimeError(f"Converter script not found: {CONVERTER_SCRIPT.name}")

    command = [
        sys.executable,
        str(CONVERTER_SCRIPT),
        stem,
    ]

    result = subprocess.run(
        command,
        cwd=str(job_dir),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
    )

    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or "No converter output was returned."
        raise RuntimeError(f"Converter failed: {details}")

    if not output_path.is_file():
        raise RuntimeError("The converter did not create the .mmg output file.")

    if output_path.stat().st_size == 0:
        raise RuntimeError("The converter created an empty .mmg output file.")


def stream_download(output_path: Path, download_name: str) -> None:
    file_size = output_path.stat().st_size

    print("Status: 200 OK")
    print("Content-Type: application/octet-stream")
    print(f'Content-Disposition: attachment; filename="{download_name}"')
    print(f"Content-Length: {file_size}")
    print("Cache-Control: no-store")
    print()

    sys.stdout.flush()

    with output_path.open("rb") as input_file:
        shutil.copyfileobj(input_file, sys.stdout.buffer)


def main() -> None:
    if os.environ.get("REQUEST_METHOD", "").upper() != "POST":
        fail("405 Method Not Allowed", "Only POST is allowed.")

    TMP_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    job_dir = Path(tempfile.mkdtemp(prefix="rotary-", dir=str(TMP_ROOT)))

    original_name = ""
    input_name = ""
    output_name = ""

    try:
        field = cgi.FieldStorage()

        if "cnc_file" not in field:
            raise RuntimeError("No .NC file was uploaded.")

        upload = field["cnc_file"]

        if isinstance(upload, list):
            raise RuntimeError("Upload exactly one .NC file.")

        original_name = upload.filename or ""
        stem = safe_stem(original_name)

        input_name = f"{stem}.NC"
        output_name = f"{stem}.mmg"

        input_path = job_dir / input_name
        output_path = job_dir / output_name

        receive_upload(upload, input_path)
        run_converter(job_dir, stem, output_path)

        append_conversion_log(
            original_name=original_name,
            stored_name=input_name,
            output_name=output_name,
            ip_address=client_ip(),
            status="success",
            message="Converted successfully.",
        )

        stream_download(output_path, output_name)
    except subprocess.TimeoutExpired:
        message = "Converter timed out."
        append_conversion_log(original_name, input_name, output_name, client_ip(), "failure", message)
        fail("500 Internal Server Error", message)
    except Exception as exc:
        message = str(exc)
        append_conversion_log(original_name, input_name, output_name, client_ip(), "failure", message)
        fail("500 Internal Server Error", message)
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
