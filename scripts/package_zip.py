#!/usr/bin/env python3
"""Görev 10 paketleme yardımcısı: sırları dışlayarak teslim .zip arşivi üretir ve doğrular.

Doğrudan veya scripts/package.sh üzerinden çağrılır:
  python3 scripts/package_zip.py --out dist/akilli-kampus-agi-g02-teslim.zip
"""
import argparse
import hashlib
import os
import re
import stat
import sys
import zipfile
from pathlib import Path

ROOT_FILES = (
    "compose.yaml",
    "compose.browser.yaml",
    ".env.example",
    ".gitignore",
    ".gitattributes",
    "README.md",
    "contributions.md",
    "rapor.pdf",
)
ROOT_DIRS = ("config", "src", "scripts", "docs", "evidence", "results")

ESSENTIAL_ENTRIES = (
    "compose.yaml",
    "config/caddy/Caddyfile",
    "config/mosquitto/mosquitto.conf",
    "README.md",
    "contributions.md",
    "scripts/up.sh",
    "scripts/exp_failover.sh",
    "scripts/tests/06_final_check.sh",
    "scripts/package.sh",
)

FORBIDDEN_DIR_NAMES = {
    ".git", "runtime", "dist", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules",
}

FORBIDDEN_PATH_PATTERNS = (
    re.compile(r"(^|/)\.env(\..+)?$"),
    re.compile(r"(^|/)runtime(/|$)"),
    re.compile(r"(^|/)\.git(/|$)"),
    re.compile(r"(^|/)dist(/|$)"),
    re.compile(r"(^|/)__pycache__(/|$)"),
    re.compile(r"\.(key|pem|pw|keylog|pyc|pyo)$", re.IGNORECASE),
    re.compile(r"(^|/)passwd$"),
    re.compile(r"(^|/)(\.DS_Store|Thumbs\.db)$"),
    re.compile(r"^docs/(hipotezler|sensor-senaryosu|mqtt-veri-sozlesmesi|kisi-3-inceleme-ve-uygulama-plani)\.md$"),
    re.compile(r"^results/raw/mqtt_messages\.csv$"),
    re.compile(r"(^|/)\.test-"),
)

# .env.example açıkça izinli şablondur (gerçek sır içermez).
ALLOWED_EXCEPTIONS = {".env.example"}


def is_forbidden(rel_posix):
    if rel_posix in ALLOWED_EXCEPTIONS:
        return False
    return any(pat.search(rel_posix) for pat in FORBIDDEN_PATH_PATTERNS)


def collect_files(root):
    root = Path(root).resolve()
    included, excluded = [], []

    for name in ROOT_FILES:
        path = root / name
        if path.is_file():
            if is_forbidden(name):
                excluded.append(name)
            else:
                included.append((name, path))

    for dirname in ROOT_DIRS:
        base = root / dirname
        if not base.is_dir():
            continue
        for current, dirs, files in os.walk(base):
            rel_dir = Path(current).relative_to(root).as_posix()
            # Yasaklı dizinlere hiç girme
            kept_dirs = []
            for d in sorted(dirs):
                d_rel = f"{rel_dir}/{d}"
                if d in FORBIDDEN_DIR_NAMES or is_forbidden(d_rel):
                    excluded.append(d_rel + "/")
                else:
                    kept_dirs.append(d)
            dirs[:] = kept_dirs

            for fname in sorted(files):
                fpath = Path(current) / fname
                if not fpath.is_file():
                    continue
                rel = fpath.relative_to(root).as_posix()
                if is_forbidden(rel):
                    excluded.append(rel)
                else:
                    included.append((rel, fpath))

    included.sort(key=lambda item: item[0])
    excluded.sort()
    return included, excluded


def verify_archive(zip_path, prefix, require_pdf=True):
    errors = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            errors.append(f"CRC hatası: {bad}")
        names = zf.namelist()
        rel_names = set()
        for name in names:
            rel = name[len(prefix) + 1:] if prefix and name.startswith(prefix + "/") else name
            rel_names.add(rel)
            if is_forbidden(rel):
                errors.append(f"yasaklı dosya arşive sızmış: {rel}")
        for essential in ESSENTIAL_ENTRIES:
            if essential not in rel_names:
                errors.append(f"zorunlu dosya eksik: {essential}")
        if require_pdf and "rapor.pdf" not in rel_names:
            errors.append("zorunlu rapor.pdf arşivde yok")
    return errors


def build_archive(root, out_path, prefix, allow_missing_pdf=False, dry_run=False):
    root = Path(root).resolve()
    out_path = Path(out_path)
    included, excluded = collect_files(root)
    rel_set = {rel for rel, _ in included}

    if not allow_missing_pdf and "rapor.pdf" not in rel_set:
        raise FileNotFoundError(
            "rapor.pdf bulunamadı (henüz derlenmediyse --allow-missing-pdf ile paketleyebilirsiniz)"
        )

    if dry_run:
        return {"files": len(included), "excluded": excluded, "included": [r for r, _ in included]}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for rel, fpath in included:
                arcname = f"{prefix}/{rel}" if prefix else rel
                data = fpath.read_bytes()
                info = zipfile.ZipInfo(arcname)
                st = fpath.stat()
                # POSIX izinlerini koru; kabuk betiklerini her platformda çalıştırılabilir (0755) işaretle.
                mode = stat.S_IMODE(st.st_mode)
                if rel.endswith(".sh"):
                    mode = 0o755
                elif mode == 0:
                    mode = 0o644
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, data)

        errors = verify_archive(tmp_path, prefix, require_pdf=not allow_missing_pdf)
        if errors:
            raise RuntimeError("Arşiv doğrulaması başarısız: " + "; ".join(errors))

        tmp_path.replace(out_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    sha256 = hashlib.sha256(out_path.read_bytes()).hexdigest()
    sha_path = out_path.with_name(out_path.name + ".sha256")
    sha_path.write_text(f"{sha256}  {out_path.name}\n", encoding="utf-8")
    return {
        "zip_path": str(out_path),
        "sha256_path": str(sha_path),
        "sha256": sha256,
        "size_bytes": out_path.stat().st_size,
        "files": len(included),
        "excluded": excluded,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=Path(__file__).resolve().parents[1], type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--prefix", default="akilli-kampus-agi-g02", help="zip içi kök klasör adı")
    parser.add_argument("--allow-missing-pdf", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    try:
        res = build_archive(
            args.root, args.out, args.prefix,
            allow_missing_pdf=args.allow_missing_pdf,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, RuntimeError) as exc:
        sys.exit(f"HATA: {exc}")

    if args.dry_run:
        print(f"DRY-RUN: {res['files']} dosya dahil edilecek, {len(res['excluded'])} yol hariç tutuldu")
        for rel in res["included"]:
            print(f"  + {rel}")
        for rel in res["excluded"]:
            print(f"  - {rel}")
        return

    size_mb = res["size_bytes"] / (1024 * 1024)
    print(f"Paket oluşturuldu ve doğrulandı: {res['zip_path']}")
    print(f"  Dosya sayısı : {res['files']}")
    print(f"  Boyut        : {size_mb:.2f} MiB ({res['size_bytes']} bayt)")
    print(f"  SHA-256      : {res['sha256']}")
    print(f"  Özet dosyası : {res['sha256_path']}")
    if res["excluded"]:
        print(f"  Hariç tutulan: {len(res['excluded'])} yasaklı/yerel yol")


if __name__ == "__main__":
    main()
