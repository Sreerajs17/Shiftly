"""Download MongoDB, Kafka and Java into tools/. No admin rights, no Windows services.

Delete the tools folder to remove everything again."""
import hashlib
import re
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"

# name, folder it becomes, publisher, file, where its published checksum lives
ITEMS = [
    ("Java 21 (needed to run Kafka)", "jdk*", "Microsoft",
     "https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip",
     "https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip.sha256sum.txt"),
    ("Apache Kafka 4.4.0", "kafka_*", "Apache Software Foundation",
     "https://dlcdn.apache.org/kafka/4.4.0/kafka_2.13-4.4.0.tgz",
     "https://downloads.apache.org/kafka/4.4.0/kafka_2.13-4.4.0.tgz.sha512"),
    ("MongoDB Community 8.0.40", "mongodb*", "MongoDB Inc.",
     "https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.40.zip",
     "https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.40.zip.sha256"),
]


def fetch(url: str, method: str = "GET"):
    if not url.startswith(("https://", "http://127.0.0.1")):  # the second is for testing
        raise ValueError(f"Refusing to download from {url}")
    request = urllib.request.Request(url, method=method, headers={"User-Agent": "shiftly-installer"})
    return urllib.request.urlopen(request, timeout=60)  # scheme checked above # nosec B310


def size_of(url: str) -> int:
    with fetch(url, "HEAD") as r:
        return int(r.headers.get("Content-Length") or 0)


def published_checksum(url: str) -> str:
    with fetch(url) as r:
        text = r.read().decode("ascii", "replace").strip()
    if ":" in text:  # Apache writes "file: 1A2B 3C4D ..." over several lines
        value = re.sub(r"[^0-9a-f]", "", text.split(":", 1)[1].lower())
    else:
        value = text.split()[0].lower()
    if len(value) not in (64, 128):
        raise ValueError(f"Could not read the checksum at {url}")
    return value


def hasher(checksum: str):
    return hashlib.sha256() if len(checksum) == 64 else hashlib.sha512()


def already_downloaded(target: Path, checksum: str) -> bool:
    """True if an earlier run left a complete, unchanged copy of this file."""
    if not target.is_file():
        return False
    digest = hasher(checksum)
    with target.open("rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest() == checksum


def download(url: str, target: Path, checksum: str):
    digest = hasher(checksum)
    with fetch(url) as r, target.open("wb") as out:
        total, got, shown = int(r.headers.get("Content-Length") or 0), 0, -1
        while block := r.read(1 << 20):
            out.write(block)
            digest.update(block)
            got += len(block)
            percent = got * 100 // total if total else 0
            if percent // 10 != shown:
                shown = percent // 10
                print(f"  {percent}%  ({got >> 20} MB)", flush=True)
    if digest.hexdigest() != checksum:
        target.unlink()
        raise ValueError("The downloaded file does not match its published checksum. It was deleted.")


def move_into_place(folder: Path, target: Path, tries: int = 20):
    """Windows refuses to rename a folder while antivirus or an editor is reading it."""
    for attempt in range(tries):
        try:
            folder.rename(target)
            return
        except PermissionError:
            if attempt == 0:
                print("  another program is reading the new files, waiting...", flush=True)
            time.sleep(1)
    print("  still busy, copying the folder instead...", flush=True)
    try:
        shutil.copytree(folder, target)  # copying works while others are reading
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)  # never leave half a folder behind
        raise


def extract(archive: Path):
    """Unpack to one side first, so an interrupted run never leaves a half-installed folder."""
    for old in TOOLS.glob("_unpack*"):
        shutil.rmtree(old, ignore_errors=True)
    staging = Path(tempfile.mkdtemp(prefix="_unpack-", dir=TOOLS))
    if archive.name.endswith(".tgz"):
        if not hasattr(tarfile, "data_filter"):
            raise RuntimeError("Please use Python 3.12 or newer for this step")
        with tarfile.open(archive) as t:
            t.extractall(staging, filter="data")  # nosec B202
    else:
        with zipfile.ZipFile(archive) as z:
            # MongoDB ships huge debugging files (.pdb) that are not needed to run it
            z.extractall(staging, [n for n in z.namelist() if not n.lower().endswith(".pdb")])  # nosec B202
    for folder in list(staging.iterdir()):
        move_into_place(folder, TOOLS / folder.name)
    shutil.rmtree(staging, ignore_errors=True)


def main():
    TOOLS.mkdir(exist_ok=True)
    wanted = [item for item in ITEMS if not list(TOOLS.glob(item[1]))]
    if not wanted:
        print("Everything is already installed. Run START.bat.")
        return 0
    print(f"These will be downloaded into {TOOLS}:\n")
    total = 0
    for name, _, publisher, url, _ in wanted:
        size = size_of(url)
        saved = TOOLS / "_downloads" / url.rsplit("/", 1)[1]
        if saved.is_file() and saved.stat().st_size == size:
            print(f"  {name}\n    already downloaded, will be checked and reused\n")
            continue
        total += size
        print(f"  {name}\n    from {publisher}: {url}\n    size: {size >> 20} MB\n")
    print(f"Total download: {total >> 20} MB. Keep at least 3 GB of disk space free.")
    print("MongoDB Community Server is under the SSPL licence; Kafka is Apache 2.0; Java is GPL v2 with exception.")
    if input("\nDownload now? Type y and press Enter: ").strip().lower() != "y":
        print("Nothing was downloaded.")
        return 0
    downloads = TOOLS / "_downloads"
    downloads.mkdir(exist_ok=True)
    for name, _, _, url, checksum_url in wanted:
        print(f"\n{name}")
        archive = downloads / url.rsplit("/", 1)[1]
        checksum = published_checksum(checksum_url)
        if already_downloaded(archive, checksum):
            print("  already downloaded by an earlier run")
        else:
            download(url, archive, checksum)
        print("  checksum ok, unpacking (this can take a few minutes)...", flush=True)
        extract(archive)
        archive.unlink()
    shutil.rmtree(downloads, ignore_errors=True)
    print("\nDone. Close the app window if it is open, then double-click START.bat.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as error:
        print(f"\nStopped: {error}\nRun this again to retry. The app works without these.")
        sys.exit(1)
