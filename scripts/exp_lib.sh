#!/usr/bin/env bash
# exp_http.sh ve exp_mqtt.sh için ortak akış. Doğrudan çalıştırılmaz.
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require_env

HYPOTHESES=docs/deney-hipotezleri.md
PROFILES="P0 P1 P2" REPEATS="1 2 3" QOS_LEVELS="0 1"

# --profiles "P1" --repeats "1" --qos "0": matrisin bir bölümü. Tam matris dışındaki koşular
# resmî veriye karışmasın diye runtime/demo/ altına yazılır (Git dışında).
parse_args() {
  local kind=$1; shift
  while [[ $# -gt 0 ]]; do
    [[ $# -ge 2 ]] || die "$1 için değer gerekli"
    case "$1" in
      --profiles) PROFILES=$2 ;;
      --repeats)  REPEATS=$2 ;;
      --qos)      [[ $kind == mqtt ]] || die "--qos yalnız MQTT deneyinde kullanılır"; QOS_LEVELS=$2 ;;
      *) die "bilinmeyen seçenek: $1 (--profiles, --repeats, --qos)" ;;
    esac
    shift 2
  done
  [[ $PROFILES =~ ^P[012](\ P[012])*$ ]] || die "geçersiz profil listesi: $PROFILES"
  [[ $REPEATS =~ ^[123](\ [123])*$ ]] || die "geçersiz tekrar listesi: $REPEATS"
  [[ $QOS_LEVELS =~ ^[01](\ [01])*$ ]] || die "geçersiz QoS listesi: $QOS_LEVELS"
}

# Tekrarlar arasında profil sırası döner; makine yükündeki yavaş değişim tek profile binmez.
rotated_profiles() {
  local order
  case "$1" in 1) order="P0 P1 P2" ;; 2) order="P1 P2 P0" ;; 3) order="P2 P0 P1" ;; esac
  for p in $order; do [[ " $PROFILES " != *" $p "* ]] || printf '%s ' "$p"; done
}

# begin_batch <http|mqtt> <parametre JSON'u> <netem uygulanacak servisler...>
begin_batch() {
  local kind=$1 params=$2; shift 2
  NETEM_SERVICES=("$@")
  mkdir -p runtime
  exec 9>runtime/experiment.lock
  flock -n 9 || die "başka bir deney çalışıyor (runtime/experiment.lock)"
  for s in "${NETEM_SERVICES[@]}"; do
    [[ -n $(docker compose ps -q --status running "$s") ]] || die "$s çalışmıyor — önce ./scripts/up.sh"
  done
  BATCH=$(date +%Y%m%dT%H%M%S)
  if [[ $PROFILES == "P0 P1 P2" && $REPEATS == "1 2 3" && $QOS_LEVELS == "0 1" ]]; then
    RAW="results/raw/$kind/$BATCH" EVIDENCE="evidence/netem/${kind}_$BATCH"
  else
    RAW="runtime/demo/$kind/$BATCH" EVIDENCE="runtime/demo/$kind/$BATCH/netem"
    info "Kısmi matris: kayıtlar resmî veri değildir → $RAW"
  fi
  mkdir -p "$RAW" "$EVIDENCE"
  printf 'exp_id,service,profile,packets,netem_dropped,ping_before_ms,ping_during_ms,ping_after_ms\n' > "$RAW/netem.csv"
  local dirty=false images
  [[ -z $(git status --porcelain -- compose.yaml config scripts src 2>/dev/null) ]] || dirty=true
  images=$(docker compose images --format json | docker compose exec -T client1 \
    jq -c '[.[] | {container: .ContainerName, image: (.Repository + ":" + .Tag), id: .ID}] | sort_by(.container)')
  cat > "$RAW/manifest.json" <<JSON
{
  "batch": "$BATCH",
  "kind": "$kind",
  "started_at": "$(date -Is)",
  "group_id": "$GROUP_ID",
  "kernel": "$(uname -sr)",
  "os": "$(. /etc/os-release && printf '%s' "$PRETTY_NAME")",
  "docker_engine": "$(docker version --format '{{.Server.Version}}')",
  "compose": "$(docker compose version --short)",
  "tc": "$(dx client1 tc -V | tr -d '\n')",
  "git_commit": "$(git rev-parse HEAD 2>/dev/null || echo yok)",
  "git_dirty": $dirty,
  "scripts_sha256": "$(cat scripts/netem.sh scripts/exp_lib.sh "scripts/exp_$kind.sh" scripts/http_measure.py src/iot/sensor.py src/iot/collector.py | sha256sum | cut -d' ' -f1)",
  "hypotheses_sha256": "$(sha256sum "$HYPOTHESES" | cut -d' ' -f1)",
  "profiles": {"P0": "netem yok", "P1": "delay 50ms", "P2": "delay 50ms loss 1%"},
  "netem_services": "${NETEM_SERVICES[*]}",
  "parameters": $params,
  "images": $images
}
JSON
}

clear_all() { for s in "${NETEM_SERVICES[@]}"; do bash scripts/netem.sh clear "$s"; done; }

target_of() { if [[ $1 == client1 ]]; then echo "$IP_PROXY_USERS"; else echo "$IP_BROKER_DEV"; fi; }

# ping_check <servis> <evre>: çıktıyı kanıta ekler, ortalama RTT'yi PING_AVG'e yazar.
ping_check() {
  local out
  out=$(dxr "$1" ping -n -c 10 -i 0.2 -W 2 "$(target_of "$1")" 2>&1) || info "uyarı: $1 $2 ping çıkış kodu sıfır değil"
  printf '\n--- %s | %s | ping %s\n%s\n' "$(date -Is)" "$1" "$2" "$out" >> "$LOG"
  PING_AVG=$(awk -F/ '/^rtt/ {print $5}' <<<"$out")
}

# qdisc_check <servis> <evre>: tc -s çıktısını kanıta ekler; netem paket/kayıp sayacını QDISC'e yazar.
qdisc_check() {
  local out
  out=$(bash scripts/netem.sh show "$1")
  printf '\n--- %s | %s | tc -s qdisc %s\n%s\n' "$(date -Is)" "$1" "$2" "$out" >> "$LOG"
  QDISC=$(awk '/^qdisc/ {n=($2=="netem")} n && /Sent/ {gsub(/[(,]/,""); print $4, $7; exit}' <<<"$out")
}

# measured_run <exp_id> <profil> <komut...>: temizle → ping → uygula → qdisc → ping → ölç → qdisc → temizle → ping
measured_run() {
  local id=$1 profile=$2 s rc=0; shift 2
  local -A before=() during=() start=() stop=()
  LOG="$EVIDENCE/$id.log"
  printf '# %s | profil %s | %s\n' "$id" "$profile" "$(date -Is)" > "$LOG"
  clear_all >> "$LOG"
  for s in "${NETEM_SERVICES[@]}"; do ping_check "$s" "profil öncesi"; before[$s]=$PING_AVG; done
  for s in "${NETEM_SERVICES[@]}"; do bash scripts/netem.sh apply "$s" "$profile" >> "$LOG"; done
  for s in "${NETEM_SERVICES[@]}"; do
    ping_check "$s" "profil etkin"; during[$s]=$PING_AVG
    qdisc_check "$s" "ölçüm öncesi"; start[$s]=$QDISC
  done
  "$@" || rc=$?
  for s in "${NETEM_SERVICES[@]}"; do qdisc_check "$s" "ölçüm sonrası"; stop[$s]=$QDISC; done
  clear_all >> "$LOG"
  for s in "${NETEM_SERVICES[@]}"; do
    ping_check "$s" "temizlik sonrası"
    local packets='' drops=''
    if [[ -n ${start[$s]} && -n ${stop[$s]} ]]; then
      packets=$(( ${stop[$s]% *} - ${start[$s]% *} )); drops=$(( ${stop[$s]#* } - ${start[$s]#* } ))
    fi
    printf '%s,%s,%s,%s,%s,%s,%s,%s\n' "$id" "$s" "$profile" "$packets" "$drops" \
      "${before[$s]}" "${during[$s]}" "$PING_AVG" >> "$RAW/netem.csv"
  done
  return "$rc"
}
