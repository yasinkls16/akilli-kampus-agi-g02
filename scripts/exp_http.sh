#!/usr/bin/env bash
# Görev 6–7 — HTTP matrisi: P0/P1/P2 × 3 tekrar × (10 ısınma + 100 ölçüm) = 900 ölçüm isteği.
#   ./scripts/exp_http.sh
#   ./scripts/exp_http.sh --profiles P2 --repeats 1     (canlı gösterim; resmî veri değildir)
. "$(dirname "$0")/exp_lib.sh"
parse_args http "$@"
begin_batch http '{"path": "/ping", "http_version": "HTTP/1.1", "connection": "koşu başına tek kalıcı bağlantı", "warmup": 10, "count": 100, "interval_ms": 200, "timeout_s": 5}' client1
trap 'clear_all || true' EXIT
trap 'exit 130' INT TERM

http_run() {
  dx client1 python -u - --exp-id "$1" --repeat "$3" --profile "$2" \
    --url "https://$PORTAL/ping" --ca /trust/caddy-root.crt \
    --warmup 10 --count 100 --interval 0.2 --timeout 5 < scripts/http_measure.py > "$RAW/$1.csv"
}

for r in $REPEATS; do
  for p in $(rotated_profiles "$r"); do
    id="$GROUP_ID-http-$p-r$r-$BATCH"
    log "$id"
    measured_run "$id" "$p" http_run "$id" "$p" "$r" || die "$id ölçümü tamamlanamadı"
    [[ $(grep -c ',measure,' "$RAW/$id.csv") -eq 100 ]] || die "$id: 100 ölçüm satırı yok"
    info "$(awk -F, '$5=="measure" {n++; ok+=($9=="true")} END {printf "%d istek, %d başarılı", n, ok}' "$RAW/$id.csv")"
  done
done
log "Bitti: $RAW"
