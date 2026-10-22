"""Download saved evidence for one selected bill or order, never the full archive."""

from pathlib import Path
import subprocess


def download_evidence_folder(folder):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    remote = f"onedrive:OPS-1 Operations/FY27 Finances/screenshots/{folder.name}"
    print(f"Syncing saved evidence for {folder.name}...")
    try:
        result = subprocess.run(
            ["rclone", "copy", "--ignore-checksum", "--ignore-size", "--update", remote, str(folder)],
            capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        reason = "download timed out after 60 seconds"
    except OSError as error:
        reason = str(error)
    else:
        if result.returncode == 0:
            print(f"  Saved evidence synced: {folder}")
            return True
        reason = result.stderr.strip().split("\n")[0] if result.stderr else "copy failed"
    print(f"  Saved evidence sync incomplete for {folder.name}: {reason}\n"
          f"  Continuing with local files in {folder}. Missing or unverified evidence "
          "must still be captured or supplied before upload.")
    return False
