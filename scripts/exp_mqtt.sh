#!/usr/bin/env bash
# Görev 6–7 — MQTT matrisi: P0/P1/P2 × QoS 0/1 × 3 tekrar = 18 koşu; sensör başına 120 mesaj, 1 Hz, 15 s bekleme.
#   ./scripts/exp_mqtt.sh
#   ./scripts/exp_mqtt.sh --profiles P2 --qos 1 --repeats 1     (canlı gösterim; resmî veri değildir)
. "$(dirname "$0")/exp_lib.sh"
parse_args mqtt "$@"
COUNT=120 DRAIN=15
begin_batch mqtt "{\"count_per_sensor\": $COUNT, \"interval_s\": 1, \"drain_s\": $DRAIN, \"subscribe_qos\": 1, \"retain\": false, \"clean_start\": true, \"session_expiry_s\": 0, \"seeds\": {\"sensor1\": 101, \"sensor2\": 202}}" sensor1 sensor2

finish() {
  clear_all || true
  info "Sensörler .env ayarına (SENSOR_AUTOSTART=${SENSOR_AUTOSTART:-1}) döndürülüyor"
  docker compose up -d --no-build --no-deps sensor1 sensor2 >/dev/null 2>&1 || info "uyarı: sensörler geri açılamadı; ./scripts/up.sh çalıştırın"
}
trap finish EXIT
trap 'exit 130' INT TERM

# Canlı yayın aynı arayüzü ve collector'ı kullanır; deney boyunca kapalı tutulur.
SENSOR_AUTOSTART=0 docker compose up -d --no-build --no-deps sensor1 sensor2 >/dev/null 2>&1 || die "sensörler beklemeye alınamadı"

collector_ready() { dx collector test -f /tmp/collector.subscribed; }

mqtt_run() {
  local id=$1 profile=$2 qos=$3 repeat=$4 pids=() rc=0 s seed
  collector_ready || die "collector abone değil; yayın başlatılmadı"
  for s in sensor1 sensor2; do
    seed=101; [[ $s == sensor1 ]] || seed=202
    dx "$s" python sensor.py --run --exp-id "$id" --repeat "$repeat" --profile "$profile" --qos "$qos" \
      --count "$COUNT" --interval 1 --seed "$seed" > "$RAW/${id}_$s.jsonl" &
    pids+=("$!")
  done
  # Sıfır dışı kod, gönderilemeyen mesaj olduğunu bildirir. Bu bir ölçüm sonucudur, koşuyu iptal etmez.
  for s in "${pids[@]}"; do wait "$s" || rc=$?; done
  [[ $rc -eq 0 ]] || info "uyarı: gönderici çıkış kodu $rc (failed kayıtlar JSONL içinde)"
  sleep "$DRAIN"
  collector_ready || info "uyarı: collector koşu sonunda abone değil"
  awk -F, -v id="$id" '{sub(/\r$/, "")} NR==1 || $2==id' results/raw/mqtt_messages.csv > "$RAW/${id}_received.csv"
}

for r in $REPEATS; do
  for p in $(rotated_profiles "$r"); do
    levels=$QOS_LEVELS; [[ $r != 2 || $levels != "0 1" ]] || levels="1 0"
    for q in $levels; do
      id="$GROUP_ID-mqtt-$p-q$q-r$r-$BATCH"
      log "$id — $(date +%T)"
      measured_run "$id" "$p" mqtt_run "$id" "$p" "$q" "$r"
      for s in sensor1 sensor2; do
        [[ $(wc -l < "$RAW/${id}_$s.jsonl") -eq $COUNT ]] || die "$id: $s için $COUNT gönderici kaydı yok"
      done
      info "üretilen $((2 * COUNT)), collector satırı $(($(wc -l < "$RAW/${id}_received.csv") - 1))"
    done
  done
done
log "Bitti: $RAW"
