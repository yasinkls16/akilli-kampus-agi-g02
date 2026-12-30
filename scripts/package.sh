#!/usr/bin/env bash
# Görev 10 — Teslim zip paketi oluşturma ve doğrulama.
# Sırları, özel anahtarları, runtime/ dizinini ve yerel çalışma belgelerini kesinlikle hariç tutar;
# arşivi oluşturduktan sonra CRC, sızıntı ve zorunlu dosya kontrolü yapar.
#
# Kullanım:
#   ./scripts/package.sh                          dist/akilli-kampus-agi-<GROUP_ID>-teslim.zip üretir
#   ./scripts/package.sh --out /tmp/teslim.zip    özel çıktı yolu
#   ./scripts/package.sh --allow-missing-pdf      rapor.pdf olmadan ara paket üret
#   ./scripts/package.sh --skip-check             paket öncesi statik kontrolü atla
#   ./scripts/package.sh --dry-run                zip yazmadan dahil/hariç listesini göster
. "$(dirname "$0")/lib.sh"

GROUP="${GROUP_ID:-g02}"
OUT="dist/akilli-kampus-agi-${GROUP}-teslim.zip"
ALLOW_MISSING_PDF=false
SKIP_CHECK=false
DRY_RUN=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      [[ $# -ge 2 ]] || die "--out için dosya yolu gerekli"
      OUT=$2
      shift
      ;;
    --allow-missing-pdf) ALLOW_MISSING_PDF=true ;;
    --skip-check)        SKIP_CHECK=true ;;
    --dry-run)           DRY_RUN=true ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *) die "bilinmeyen seçenek: $1 (--out, --allow-missing-pdf, --skip-check, --dry-run)" ;;
  esac
  shift
done

PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python

if [[ $SKIP_CHECK == false && $DRY_RUN == false ]]; then
  log "Paket öncesi statik doğrulama (06_final_check.sh --static-only)"
  CHECK_ARGS=(--static-only --no-log)
  [[ $ALLOW_MISSING_PDF == true ]] && CHECK_ARGS+=(--skip-pdf)
  bash scripts/tests/06_final_check.sh "${CHECK_ARGS[@]}" ||
    die "Statik kontrol başarısız — paket üretilmedi (zorlamak için --skip-check)"
fi

log "Teslim paketi hazırlanıyor → $OUT"
PKG_ARGS=(--root "$ROOT" --out "$OUT" --prefix "akilli-kampus-agi-${GROUP}")
[[ $ALLOW_MISSING_PDF == true ]] && PKG_ARGS+=(--allow-missing-pdf)
[[ $DRY_RUN == true ]] && PKG_ARGS+=(--dry-run)

"$PY" scripts/package_zip.py "${PKG_ARGS[@]}"
