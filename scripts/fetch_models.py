#!/usr/bin/env python3
"""Download TinyASR models per INTEGRATION.md (models.json + version rule)."""

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_URL = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models.json"
DEFAULT_LIB_VERSION = 10


def norm(code: str) -> str:
    return code.strip().lower().replace("_", "-")


def detect_lib_version() -> int:
    lib_rs = ROOT / "vendor" / "tinyasr" / "src" / "lib.rs"
    m = re.search(r"pub fn version\(\)\s*->\s*u32\s*\{\s*(\d+)\s*\}", lib_rs.read_text(encoding="utf-8"))
    return int(m.group(1)) if m else DEFAULT_LIB_VERSION


def resolve(entries: list, lib_version: int) -> dict:
    best = {}
    for e in entries:
        if e["version"] > lib_version:
            continue
        for code in e["languages"]:
            if code not in best or e["version"] > best[code]["version"]:
                best[code] = e
    return best


def pick_code(best: dict, requested: str) -> str:
    target = norm(requested)
    for k in best:
        if norm(k) == target:
            return k
    base = target.split("-")[0]
    matches = [k for k in best if norm(k).split("-")[0] == base]
    if not matches:
        raise SystemExit(f"code {requested!r} is not available for lib version <= {lib_version_max(best)}")
    def order(k: str):
        langs = best[k]["languages"]
        return langs.index(k) if k in langs else 999
    return sorted(matches, key=order)[0]


def lib_version_max(best: dict) -> int:
    return max((e["version"] for e in best.values()), default=0)


def http_get(url: str, dest: Path) -> None:
    if shutil.which("curl"):
        subprocess.run(
            ["curl", "-fSL", "--retry", "3", "--retry-all-errors", "--connect-timeout", "20", "-o", str(dest), url],
            check=True,
        )
        return
    req = urllib.request.Request(url, headers={"User-Agent": "tinyasr-local-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def fetch_manifest(cache_path: Path, offline: bool) -> list:
    if offline:
        if not cache_path.exists():
            raise SystemExit(f"offline mode: no cached {cache_path}")
        return json.loads(cache_path.read_text(encoding="utf-8"))

    fresh = cache_path.exists() and (time.time() - cache_path.stat().st_mtime) < 24 * 3600
    if fresh:
        return json.loads(cache_path.read_text(encoding="utf-8"))

    tmp = cache_path.with_suffix(".json.part")
    try:
        http_get(MANIFEST_URL, tmp)
        raw = tmp.read_bytes()
        data = json.loads(raw.decode("utf-8"))
        os.replace(tmp, cache_path)
        return data
    except Exception as exc:
        if tmp.exists():
            tmp.unlink()
        if cache_path.exists():
            print(f"warning: cannot refresh models.json ({exc}), using cache", file=sys.stderr)
            return json.loads(cache_path.read_text(encoding="utf-8"))
        raise


def download_and_unpack(url: str, dest: Path, version: int) -> None:
    fd_gz, tmp_gz = tempfile.mkstemp(prefix=".dl-", suffix=".gz", dir=dest.parent)
    os.close(fd_gz)
    tmp_out = tmp_gz + ".unpacked"
    try:
        http_get(url, Path(tmp_gz))
        with gzip.open(tmp_gz, "rb") as src, open(tmp_out, "wb") as out:
            shutil.copyfileobj(src, out)
        os.replace(tmp_out, dest)
    finally:
        for p in (tmp_gz, tmp_out):
            if os.path.exists(p):
                os.remove(p)
    print(f"  unpacked {dest.name} ({dest.stat().st_size / 1e6:.1f} MB), version {version}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codes", default="ru,zh", help="speech base codes to download (default: ru,zh)")
    parser.add_argument("--lib-version", type=int, default=None, help="override tinyasr version()")
    parser.add_argument("--dir", type=Path, default=ROOT / "models", help="output models directory")
    parser.add_argument("--offline", action="store_true", help="use cached models.json only")
    parser.add_argument("--with-tinypar", action="store_true", help="also download tinypar paragraphs model")
    args = parser.parse_args()

    lib_version = args.lib_version if args.lib_version is not None else detect_lib_version()
    print(f"tinyasr lib_version = {lib_version}")

    args.dir.mkdir(parents=True, exist_ok=True)
    entries = fetch_manifest(args.dir / "models.json", args.offline)
    best = resolve(entries, lib_version)

    wanted: dict[str, list[str]] = {}
    file_info: dict[str, dict] = {}
    code_map: dict[str, dict] = {}

    for req_code in [c.strip() for c in args.codes.split(",") if c.strip()]:
        code = pick_code(best, req_code)
        e = best[code]
        filename = os.path.basename(e["model"])
        if filename.endswith(".gz"):
            filename = filename[:-3]
        wanted.setdefault(filename, [])
        for c in e["languages"]:
            if norm(c) not in [norm(x) for x in wanted[filename]] and c not in ("tinylid", "tinypar", "silero-vad"):
                wanted[filename].append(c)
        if e["model"] not in [file_info[f]["url"] for f in file_info]:
            file_info[filename] = {"url": e["model"], "version": e["version"]}
        else:
            file_info[filename]["version"] = max(file_info[filename]["version"], e["version"])
        code_map[req_code] = {"code": code, "file": filename}

    for helper in ["silero-vad", "tinylid"] + (["tinypar"] if args.with_tinypar else []):
        key = pick_code(best, helper)
        e = best[key]
        filename = os.path.basename(e["model"])
        if filename.endswith(".gz"):
            filename = filename[:-3]
        file_info.setdefault(filename, {"url": e["model"], "version": e["version"]})

    meta_path = args.dir / ".meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    for filename, info in file_info.items():
        dest = args.dir / filename
        rec = meta.get(filename, {})
        if dest.exists() and rec.get("url") == info["url"] and rec.get("version") == info["version"]:
            if info["version"] <= lib_version:
                print(f"skip {filename} (version {info['version']}, up to date)")
                continue
        if info["version"] > lib_version:
            raise SystemExit(f"resolved version {info['version']} > lib_version {lib_version} for {filename}")
        print(f"download {info['url']} (version {info['version']})")
        download_and_unpack(info["url"], dest, info["version"])
        meta[filename] = info

    tmp_meta = meta_path.with_suffix(".json.part")
    tmp_meta.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_meta, meta_path)

    summary = {"lib_version": lib_version, "codes": code_map, "files": file_info}
    (args.dir / "resolved.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nResolved:")
    for req, info in code_map.items():
        print(f"  --lang {info['code']}  ->  models/{info['file']}")


if __name__ == "__main__":
    main()
