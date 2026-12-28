#!/usr/bin/env bash
# Görev 8 — app1 kesinti ve toparlanma (failover) deneyi:
#   3 tekrar × 90 s (0–30 s normal, t=30 s app1 stop, t=60 s app1 start, 60–90 s toparlanma)
#
# Kullanım:
#   ./scripts/exp_failover.sh                     resmî 3 tekrar → results/raw/failover/
#   ./scripts/exp_failover.sh --repeats 1         tek canlı gösterim → runtime/demo/failover/
#   ./scripts/exp_failover.sh --stop-at 15 --start-at 30 --duration 45 --repeats 1
. "$(dirname "$0")/lib.sh"
require_env

REPEATS="1 2 3"
STOP_AT=30
START_AT=60
DURATION=90
INTERVAL=1
TIMEOUT=1

while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || die "$1 için değer gerekli"
  case "$1" in
    --repeats)  REPEATS=$2 ;;
    --stop-at)  STOP_AT=$2 ;;
    --start-at) START_AT=$2 ;;
    --duration) DURATION=$2 ;;
    --interval) INTERVAL=$2 ;;
    --timeout)  TIMEOUT=$2 ;;
    *) die "bilinmeyen seçenek: $1 (--repeats, --stop-at, --start-at, --duration, --interval, --timeout)" ;;
  esac
  shift 2
done

[[ $REPEATS =~ ^[123](\ [123])*$ ]] || die "geçersiz tekrar listesi: $REPEATS"
awk -v s="$STOP_AT" -v a="$START_AT" -v d="$DURATION" -v i="$INTERVAL" -v t="$TIMEOUT" \
  'BEGIN { exit !(s > 0 && a > s && d > a && i > 0 && t > 0) }' ||
  die "zamanlama geçersiz: 0 < stop-at ($STOP_AT) < start-at ($START_AT) < duration ($DURATION), interval/timeout > 0"

mkdir -p runtime
exec 9>runtime/experiment.lock
flock -n 9 || die "başka bir deney çalışıyor (runtime/experiment.lock)"

for s in proxy app1 app2 client1; do
  [[ -n $(dc ps -q --status running "$s") ]] || die "$s çalışmıyor — önce ./scripts/up.sh"
done

# Failover deneyi temiz ağda (P0) koşar; client1 üzerinde eski netem kuralı bırakılmaz.
bash scripts/netem.sh clear client1 >/dev/null 2>&1 || true

BATCH=$(date +%Y%m%dT%H%M%S)
IS_OFFICIAL=false
if [[ $REPEATS == "1 2 3" && $STOP_AT == 30 && $START_AT == 60 && $DURATION == 90 && $INTERVAL == 1 && $TIMEOUT == 1 ]]; then
  IS_OFFICIAL=true
  RAW="results/raw/failover/$BATCH"
  EVIDENCE="evidence/failover/$BATCH"
else
  RAW="runtime/demo/failover/$BATCH"
  EVIDENCE="runtime/demo/failover/$BATCH/logs"
  info "Kısmi veya özel parametre: kayıtlar resmî veri değildir → $RAW"
fi
mkdir -p "$RAW" "$EVIDENCE"

PROBE_PID=""
cleanup() {
  if [[ -n ${PROBE_PID:-} ]] && kill -0 "$PROBE_PID" 2>/dev/null; then
    kill "$PROBE_PID" 2>/dev/null || true
    wait "$PROBE_PID" 2>/dev/null || true
  fi
  # Kesinti veya Ctrl+C sonrasında app1 asla kapalı bırakılmaz.
  dc start app1 >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM

now_epoch() { date +%s.%N; }

sleep_until() {
  local target=$1 rem
  rem=$(awk -v t="$target" -v n="$(now_epoch)" 'BEGIN { d = t - n; printf (d > 0 ? "%.3f" : "0"), d }')
  [[ $rem == "0" ]] || sleep "$rem"
}

wait_app_healthy() {
  local svc=$1 status cid
  cid=$(dc ps -q "$svc")
  [[ -n $cid ]] || die "$svc konteyneri bulunamadı"
  for _ in $(seq 1 60); do
    status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)
    [[ $status == "healthy" ]] && return 0
    sleep 0.5
  done
  die "$svc 30 saniyede healthy olmadı (son durum: ${status:-bilinmiyor})"
}

wait_both_backends_ready() {
  # Tekrar başlamadan önce Caddy'nin her iki backend'e de trafik dağıttığını doğrular.
  local seen1=0 seen2=0 inst
  for _ in $(seq 1 20); do
    inst=$(dx client1 curl -sS --max-time 2 --cacert /trust/caddy-root.crt -i "https://$PORTAL/ping" 2>/dev/null |
      tr -d '\r' | awk 'tolower($1)=="x-instance:" {print $2; exit}')
    [[ $inst == app1 ]] && seen1=1
    [[ $inst == app2 ]] && seen2=1
    if [[ $seen1 -eq 1 && $seen2 -eq 1 ]]; then
      return 0
    fi
    sleep 0.5
  done
  die "Caddy her iki örneğe (app1 ve app2) yönlendirme yapmadı (app1=$seen1, app2=$seen2)"
}

dirty=false
[[ -z $(git status --porcelain -- compose.yaml config scripts src 2>/dev/null) ]] || dirty=true
images=$(dc images --format json | dx client1 \
  jq -c '[.[] | {container: .ContainerName, image: (.Repository + ":" + .Tag), id: .ID}] | sort_by(.container)')
cat > "$RAW/manifest.json" <<JSON
{
  "batch": "$BATCH",
  "kind": "failover",
  "official": $IS_OFFICIAL,
  "started_at": "$(date -Is)",
  "group_id": "$GROUP_ID",
  "kernel": "$(uname -sr)",
  "os": "$(. /etc/os-release && printf '%s' "$PRETTY_NAME")",
  "docker_engine": "$(docker version --format '{{.Server.Version}}')",
  "compose": "$(dc version --short)",
  "git_commit": "$(git rev-parse HEAD 2>/dev/null || echo yok)",
  "git_dirty": $dirty,
  "scripts_sha256": "$(cat scripts/exp_failover.sh scripts/failover_probe.py | sha256sum | cut -d' ' -f1)",
  "caddyfile_sha256": "$(sha256sum config/caddy/Caddyfile | cut -d' ' -f1)",
  "parameters": {
    "url": "https://$PORTAL/ping",
    "repeats": "$REPEATS",
    "stop_at_s": $STOP_AT,
    "start_at_s": $START_AT,
    "duration_s": $DURATION,
    "interval_s": $INTERVAL,
    "timeout_s": $TIMEOUT,
    "target_service": "app1"
  },
  "images": $images
}
JSON

for r in $REPEATS; do
  id="$GROUP_ID-failover-r$r-$BATCH"
  log "$id (tekrar $r)"
  wait_app_healthy app1
  wait_app_healthy app2
  wait_both_backends_ready
  info "Ön koşul tamam: app1 ve app2 sağlıklı, Caddy ikisine de yönlendiriyor"

  run_start_iso=$(date -Is)
  run_start_at=$(now_epoch)
  stop_target=$(awk -v t="$run_start_at" -v s="$STOP_AT" 'BEGIN { printf "%.6f", t + s }')
  start_target=$(awk -v t="$run_start_at" -v a="$START_AT" 'BEGIN { printf "%.6f", t + a }')

  dx client1 python -u - --exp-id "$id" --repeat "$r" \
    --url "https://$PORTAL/ping" --ca /trust/caddy-root.crt \
    --duration "$DURATION" --interval "$INTERVAL" --timeout "$TIMEOUT" \
    < scripts/failover_probe.py > "$RAW/$id.csv" &
  PROBE_PID=$!

  sleep_until "$stop_target"
  stop_cmd_at=$(now_epoch)
  info "t=${STOP_AT}s: docker compose stop app1"
  dc stop app1 >> "$EVIDENCE/${id}_events.log" 2>&1
  stop_done_at=$(now_epoch)

  sleep_until "$start_target"
  start_cmd_at=$(now_epoch)
  info "t=${START_AT}s: docker compose start app1"
  dc start app1 >> "$EVIDENCE/${id}_events.log" 2>&1
  start_done_at=$(now_epoch)

  wait_app_healthy app1
  app1_healthy_at=$(now_epoch)

  probe_rc=0
  wait "$PROBE_PID" || probe_rc=$?
  PROBE_PID=""
  run_end_at=$(now_epoch)
  [[ $probe_rc -eq 0 ]] || die "$id ölçüm betiği hata verdi (çıkış kodu: $probe_rc)"

  cat > "$RAW/${id}_events.json" <<JSON
{
  "exp_id": "$id",
  "repeat": $r,
  "target_service": "app1",
  "run_start_iso": "$run_start_iso",
  "run_start_at": $run_start_at,
  "stop_cmd_at": $stop_cmd_at,
  "stop_done_at": $stop_done_at,
  "start_cmd_at": $start_cmd_at,
  "start_done_at": $start_done_at,
  "app1_healthy_at": $app1_healthy_at,
  "run_end_at": $run_end_at,
  "stop_at_s": $STOP_AT,
  "start_at_s": $START_AT,
  "duration_s": $DURATION
}
JSON

  dc logs --no-color --since "$run_start_iso" proxy > "$EVIDENCE/${id}_proxy.log" 2>&1 || true

  info "$(awk -F, 'NR>1 {n++; ok+=($8=="true"); a1+=($15=="app1" && $8=="true"); a2+=($15=="app2" && $8=="true")}
    END {printf "%d istek, %d başarılı (%d hata), app1=%d, app2=%d", n, ok, n-ok, a1, a2}' "$RAW/$id.csv")"
done

log "Bitti: $RAW"
info "Analiz için: python3 scripts/analyze_failover.py"
