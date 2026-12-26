#!/usr/bin/env bash
# Görev 7 — tc netem profilleri. Kural yalnız deney bileşeninin deney hedefine çıkan arayüzüne eklenir.
#   ./scripts/netem.sh apply <client1|sensor1|sensor2> <P0|P1|P2>
#   ./scripts/netem.sh custom <servis> delay 100ms loss 5%     (canlı gösterim; resmî profil değildir)
#   ./scripts/netem.sh show  <servis>
#   ./scripts/netem.sh clear <servis>
# P0: kural yok | P1: çıkışta 50 ms | P2: çıkışta 50 ms + %1 kayıp
. "$(dirname "$0")/lib.sh"

usage() { sed -n '3,6s/^# *//p' "$0" >&2; exit 2; }

[[ $# -ge 2 ]] || usage
action=$1 service=$2
case "$service" in
  client1)         target=$IP_PROXY_USERS ;;
  sensor1|sensor2) target=$IP_BROKER_DEV ;;
  *) die "netem yalnız client1, sensor1 ve sensor2 için kullanılabilir (istenen: $service)" ;;
esac

iface=$(dx "$service" ip -o route get "$target" | awk '{for (i=1; i<NF; i++) if ($i=="dev") {print $(i+1); exit}}')
[[ $iface =~ ^[A-Za-z0-9_.-]+$ && $iface != lo ]] || die "$service → $target çıkış arayüzü bulunamadı"

qdisc() { dxr "$service" tc qdisc show dev "$iface"; }

clear_rule() {
  if qdisc | grep -q netem; then dxr "$service" tc qdisc del dev "$iface" root; fi
  ! qdisc | grep -q netem || die "$service/$iface üzerindeki netem kuralı kaldırılamadı"
}

add_rule() {
  clear_rule
  dxr "$service" tc qdisc add dev "$iface" root netem "$@"
}

case "$action" in
  apply)
    [[ $# -eq 3 ]] || usage
    case "$3" in
      P0) clear_rule ;;
      P1) add_rule delay 50ms ;;
      P2) add_rule delay 50ms loss 1% ;;
      *)  die "bilinmeyen profil: $3 (P0, P1 veya P2)" ;;
    esac
    state=$(qdisc)
    case "$3" in
      P0) [[ $state != *netem* ]] ;;
      P1) [[ $state == *netem*'delay 50ms'* && $state != *loss* ]] ;;
      P2) [[ $state == *netem*'delay 50ms'*'loss 1%'* ]] ;;
    esac || die "$service/$iface kuralı $3 profiliyle uyuşmuyor: $state"
    printf '%s %s dev %s: %s\n' "$service" "$3" "$iface" "$state" ;;
  custom)
    [[ $# -ge 3 ]] || usage
    shift 2
    add_rule "$@"
    printf '%s özel dev %s: %s\n' "$service" "$iface" "$(qdisc)" ;;
  show)  dxr "$service" tc -s qdisc show dev "$iface" ;;
  clear) clear_rule; printf '%s dev %s: netem kuralı yok\n' "$service" "$iface" ;;
  *) usage ;;
esac
