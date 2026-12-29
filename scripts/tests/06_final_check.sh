#!/usr/bin/env bash
# Görev 10 — Final kabul kontrolü.
# Depo bütünlüğü, sır/sızıntı taraması, deney özetleri, birim testleri ve canlı Docker
# kabul testlerini (01..05) tek komutta doğrular.
#
# Kullanım:
#   ./scripts/tests/06_final_check.sh                  tam final kabul (canlı Docker gerekli)
#   ./scripts/tests/06_final_check.sh --static-only    yalnız statik, kanıt ve birim kontrolleri
#   ./scripts/tests/06_final_check.sh --skip-pdf       rapor.pdf kontrolünü atla
#   ./scripts/tests/06_final_check.sh --skip-captures  05_captures.sh yeni PCAP üretimini atla
#   ./scripts/tests/06_final_check.sh --no-log         evidence/tests/ altına log dosyası yazma
. "$(dirname "$0")/../lib.sh"

STATIC_ONLY=false
SKIP_PDF=false
SKIP_CAPTURES=false
NO_LOG=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --static-only)   STATIC_ONLY=true ;;
    --skip-pdf)      SKIP_PDF=true ;;
    --skip-captures) SKIP_CAPTURES=true ;;
    --no-log)        NO_LOG=true ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *) die "bilinmeyen seçenek: $1 (--static-only, --skip-pdf, --skip-captures, --no-log)" ;;
  esac
  shift
done

if [[ $NO_LOG == false ]]; then
  start_log 06_final_check
fi

PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python

check_nonempty() {
  local path=$1 label=${2:-$1}
  if [[ -s $path ]]; then
    pass "Dosya mevcut: $label"
  else
    fail "Eksik veya boş dosya: $label"
  fi
}

# =====================================================================
# 1. Statik yapı, güvenlik ve sır sızıntı kontrolleri
# =====================================================================
log "1. Proje dosyaları, mimari güvenlik ve sır sızıntısı"

REQUIRED_FILES=(
  compose.yaml
  compose.browser.yaml
  .env.example
  .gitignore
  README.md
  contributions.md
  config/caddy/Caddyfile
  config/mosquitto/mosquitto.conf
  config/mosquitto/acl.template
  src/app/Dockerfile
  src/app/server.py
  src/client/Dockerfile
  src/iot/Dockerfile
  src/iot/sensor.py
  src/iot/collector.py
  scripts/lib.sh
  scripts/setup.sh
  scripts/up.sh
  scripts/down.sh
  scripts/clean.sh
  scripts/versions.sh
  scripts/netinfo.sh
  scripts/netem.sh
  scripts/exp_http.sh
  scripts/exp_mqtt.sh
  scripts/exp_failover.sh
  scripts/failover_probe.py
  scripts/analyze.py
  scripts/analyze_failover.py
  scripts/report.py
  scripts/package.sh
  scripts/package_zip.py
  scripts/tests/01_http_tls.sh
  scripts/tests/02_dns.sh
  scripts/tests/03_isolation.sh
  scripts/tests/04_mqtt.sh
  scripts/tests/05_captures.sh
  scripts/tests/06_final_check.sh
)

missing_files=()
for f in "${REQUIRED_FILES[@]}"; do
  [[ -s $f ]] || missing_files+=("$f")
done
if [[ ${#missing_files[@]} -eq 0 ]]; then
  pass "Tüm zorunlu kaynak, yapılandırma ve betik dosyaları mevcut (${#REQUIRED_FILES[@]} dosya)"
else
  fail "Eksik proje dosyaları: ${missing_files[*]}"
fi

# Mimari güvenlik ayarları
if grep -qE '^[[:space:]]+internal:[[:space:]]*true' compose.yaml &&
   [[ $(grep -cE 'net\.ipv4\.ip_forward:[[:space:]]*"0"' compose.yaml) -ge 2 ]]; then
  pass "compose.yaml: backend internal:true ve proxy+broker ip_forward=0 tanımlı"
else
  fail "compose.yaml güvenlik kuralları (internal:true / ip_forward=0) eksik"
fi

if grep -q 'tls internal' config/caddy/Caddyfile &&
   grep -q 'reverse_proxy app1:8080 app2:8080' config/caddy/Caddyfile &&
   grep -q 'lb_policy round_robin' config/caddy/Caddyfile &&
   grep -q 'health_uri /health' config/caddy/Caddyfile &&
   grep -q 'fail_duration' config/caddy/Caddyfile; then
  pass "Caddyfile: TLS, round_robin, aktif ve pasif sağlık kontrolleri tanımlı"
else
  fail "Caddyfile içinde beklenen TLS/LB/sağlık kontrolü direktifleri eksik"
fi

if grep -qE '^allow_anonymous[[:space:]]+false' config/mosquitto/mosquitto.conf &&
   grep -qE '^listener[[:space:]]+8883' config/mosquitto/mosquitto.conf &&
   grep -qE '^acl_file' config/mosquitto/mosquitto.conf &&
   grep -qE '^password_file' config/mosquitto/mosquitto.conf; then
  pass "mosquitto.conf: 8883/TLS, anonim kapalı, parola ve ACL tanımlı"
else
  fail "mosquitto.conf güvenlik ayarları eksik"
fi

# Satır sonu (CRLF) kontrolü
crlf_hits=()
for f in scripts/*.sh scripts/tests/*.sh; do
  [[ -f $f ]] || continue
  if LC_ALL=C grep -q $'\r' "$f"; then
    crlf_hits+=("$f")
  fi
done
if [[ ${#crlf_hits[@]} -eq 0 ]]; then
  pass "Tüm kabuk betikleri LF satır sonu kullanıyor"
else
  fail "CRLF (\\r) içeren betikler: ${crlf_hits[*]}"
fi

# Güvensiz TLS bayrağı taraması (yorum satırları ve bu betik hariç)
insecure_hits=$(grep -rnE 'curl[[:space:]].*([[:space:]]-k([[:space:]]|$)|--insecure)' \
  scripts src --exclude='06_final_check.sh' 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#' || true)
if [[ -z $insecure_hits ]]; then
  pass "scripts/ ve src/ içinde güvensiz curl (-k / --insecure) kullanımı yok"
else
  info "$insecure_hits"
  fail "Güvensiz curl (-k / --insecure) kullanımı bulundu"
fi

# Git takip listesinde sır/yasaklı dosya kontrolü
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  leaked=$(git ls-files | grep -E '(^\.env$|^runtime/|\.key$|\.pw$|\.keylog$|(^|/)passwd$|^docs/(hipotezler|sensor-senaryosu|mqtt-veri-sozlesmesi|kisi-3-inceleme-ve-uygulama-plani)\.md$|^results/raw/mqtt_messages\.csv$)' || true)
  if [[ -z $leaked ]]; then
    pass "Git takip listesinde sır, özel anahtar veya yasaklı dosya yok"
  else
    info "$leaked"
    fail "Git içinde yasaklı/sır dosya tespit edildi"
  fi
else
  info "Git deposu dışı çalışma — git ls-files kontrolü atlandı"
fi

# =====================================================================
# 2. Kanıtlar, deney verileri, özetler ve birim testleri
# =====================================================================
log "2. Kanıtlar, deney sonuçları, tutarlılık ve birim testleri"

check_nonempty evidence/versions.txt
check_nonempty evidence/network/ip_plan.md

dns_pcaps=(evidence/pcap/dns_*.pcap)
portal_pcaps=(evidence/pcap/portal_*.pcap)
if [[ -s ${dns_pcaps[0]:-} && -s ${portal_pcaps[0]:-} ]]; then
  pass "DNS ve portal PCAP kanıtları mevcut"
else
  fail "evidence/pcap/ altında dns_*.pcap veya portal_*.pcap eksik"
fi

# Görev 6-7 özet ve grafik dosyaları
G67_FILES=(
  results/summary/summary.json
  results/summary/http_runs.csv
  results/summary/http_summary.csv
  results/summary/mqtt_runs.csv
  results/summary/mqtt_summary.csv
  results/summary/netem.csv
  results/figures/http_p95.png
  results/figures/http_basari.png
  results/figures/mqtt_teslim.png
  results/figures/mqtt_p95.png
  results/figures/gecikme_dagilimi.png
)
missing_g67=()
for f in "${G67_FILES[@]}"; do
  [[ -s $f ]] || missing_g67+=("$f")
done
if [[ ${#missing_g67[@]} -eq 0 ]]; then
  pass "Görev 6–7 tüm özet tabloları ve grafikleri mevcut"
else
  fail "Eksik Görev 6–7 çıktıları: ${missing_g67[*]}"
fi

if "$PY" scripts/report.py --check >/dev/null 2>&1; then
  pass "docs/rapor-bolum-6-7.md özet veriyle uyumlu (report.py --check)"
else
  fail "docs/rapor-bolum-6-7.md özet veriyle uyuşmuyor (report.py --check)"
fi

# Görev 8 failover ham veri, özet ve grafik doğrulaması
FO_FILES=(
  results/summary/failover_summary.json
  results/summary/failover_runs.csv
  results/summary/failover_summary.csv
  results/figures/failover_timeline.png
)
missing_fo=()
for f in "${FO_FILES[@]}"; do
  [[ -s $f ]] || missing_fo+=("$f")
done
if [[ ${#missing_fo[@]} -eq 0 ]]; then
  if "$PY" - <<'PY'
import json, sys
data = json.load(open("results/summary/failover_summary.json", encoding="utf-8"))
runs = data.get("runs", [])
agg = data.get("summary", {})
ok = (
    len(runs) == 3
    and agg.get("all_app1_returned") is True
    and agg.get("outage_app1_after_stop_sum") == 0
    and agg.get("total_requests", 0) >= 180
)
sys.exit(0 if ok else 1)
PY
  then
    pass "Görev 8 failover özetleri (3 tekrar, app1 toparlandı) ve grafiği doğrulandı"
  else
    fail "results/summary/failover_summary.json 3 tekrarlı başarılı toparlanma ölçütünü sağlamıyor"
  fi
else
  fail "Eksik Görev 8 failover çıktıları: ${missing_fo[*]} (önce ./scripts/exp_failover.sh && python3 scripts/analyze_failover.py)"
fi

# rapor.pdf kontrolü
if [[ $SKIP_PDF == true ]]; then
  info "rapor.pdf kontrolü --skip-pdf ile atlandı"
else
  if [[ -s rapor.pdf ]] && head -c 5 rapor.pdf | grep -q '%PDF-'; then
    pass "rapor.pdf mevcut ve geçerli PDF başlığına sahip"
  else
    fail "rapor.pdf eksik veya geçerli PDF değil"
  fi
fi

# Python birim testleri (discover kullanılır; harici `scripts` paketleriyle isim çakışmasını önler)
for test_file in scripts/tests/test_analyze.py scripts/tests/test_http_measure.py scripts/tests/test_failover.py scripts/tests/test_package.py; do
  if test_out=$("$PY" -m unittest discover -s scripts/tests -p "$(basename "$test_file")" 2>&1); then
    pass "Birim testi geçti: $test_file"
  else
    printf '%s\n' "$test_out"
    fail "Birim testi başarısız: $test_file"
  fi
done

if [[ -d src/iot ]]; then
  if test_out=$("$PY" -m unittest discover -s src/iot -p 'test_*.py' 2>&1); then
    pass "IoT birim testleri geçti (src/iot/test_*.py)"
  else
    printf '%s\n' "$test_out"
    fail "IoT birim testleri başarısız (src/iot/test_*.py)"
  fi
fi

# Docker gerektirmeyen bash regresyon testleri
for mock_test in scripts/tests/test_network_helpers.sh scripts/tests/test_setup_mock.sh scripts/tests/test_up_mock.sh; do
  if [[ -f $mock_test ]]; then
    if test_out=$(bash "$mock_test" 2>&1); then
      pass "Kabuk regresyon testi geçti: $mock_test"
    else
      printf '%s\n' "$test_out"
      fail "Kabuk regresyon testi başarısız: $mock_test"
    fi
  fi
done

# =====================================================================
# 3. Canlı Docker kabul testleri (01..05)
# =====================================================================
if [[ $STATIC_ONLY == true ]]; then
  log "3. Canlı Docker kabul testleri (--static-only nedeniyle atlandı)"
  info "Canlı doğrulama için ./scripts/up.sh ardından ./scripts/tests/06_final_check.sh çalıştırın"
  summary
  exit $?
fi

log "3. Canlı Docker ortamı ve kabul testleri (01..05)"
require_env

if dc config --quiet; then
  pass "docker compose config geçerli"
else
  fail "docker compose config geçersiz"
fi

stopped=()
for svc in "${SERVICES[@]}"; do
  [[ -n $(dc ps -q --status running "$svc") ]] || stopped+=("$svc")
done
if [[ ${#stopped[@]} -eq 0 ]]; then
  pass "Tüm 9 servis çalışır durumda"
else
  fail "Çalışmayan servisler: ${stopped[*]}"
fi

unhealthy=()
for svc in proxy app1 app2 collector; do
  cid=$(dc ps -q "$svc")
  st=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}no-healthcheck{{end}}' "$cid" 2>/dev/null || echo missing)
  [[ $st == healthy ]] || unhealthy+=("$svc=$st")
done
if [[ ${#unhealthy[@]} -eq 0 ]]; then
  pass "Sağlık kontrolü olan servisler healthy (proxy, app1, app2, collector)"
else
  fail "Healthy olmayan servisler: ${unhealthy[*]}"
fi

if [[ -s runtime/trust/caddy-root.crt ]] &&
   openssl x509 -in runtime/trust/caddy-root.crt -noout -checkend 86400 >/dev/null 2>&1; then
  pass "runtime/trust/caddy-root.crt geçerli X.509 sertifikası"
else
  fail "runtime/trust/caddy-root.crt eksik veya geçersiz"
fi

LIVE_SUITES=(
  scripts/tests/01_http_tls.sh
  scripts/tests/02_dns.sh
  scripts/tests/03_isolation.sh
  scripts/tests/04_mqtt.sh
)
if [[ $SKIP_CAPTURES == false ]]; then
  LIVE_SUITES+=(scripts/tests/05_captures.sh)
else
  info "05_captures.sh --skip-captures ile atlandı"
fi

for suite in "${LIVE_SUITES[@]}"; do
  log "Çalıştırılıyor: $suite"
  if bash "$suite" </dev/null; then
    pass "Kabul testi geçti: $suite"
  else
    fail "Kabul testi başarısız: $suite"
  fi
done

summary
