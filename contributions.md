# Görev paylaşımı ve devir

| Kişi | Sorumluluk | Çıktı/devir |
|---|---|---|
| 1 | Görev 1–2: kurulum, üç ağ ve yalıtım | `compose.yaml`, ağ betikleri, mimari; tam sistemde yalıtım yeniden doğrulandı. |
| 2 | Görev 3–4: web, HTTPS/TLS, Docker DNS, PCAP | Caddy, web ve DNS testleri; HTTPS geçti. Docker Desktop'ta olumsuz DNS sorgusu zaman aşımı gözlemi raporda ayrıldı. |
| 3 | Görev 5 ve 9: MQTT/TLS/ACL, iki sera sensörü, collector, hipotez hazırlığı | `src/iot`, Mosquitto ayarı, setup, `04_mqtt.sh`, Bölüm 5 taslağı ve [kanıt manifesti](evidence/tests/mqtt-phase5/manifest.json). İki canlı güvenlik koşusu geçti. Yerel hipotez belgesi depoda olmadığı için Görev 6–7'de sınanmadı. |
| 4 | Görev 6–7: `tc netem`, HTTP ve MQTT deney matrisleri, analiz | `scripts/netem.sh`, `exp_http.sh`, `exp_mqtt.sh`, `http_measure.py`, `analyze.py`, `report.py`; 900 HTTP isteği ve 18 MQTT koşusunun ham verisi, grafikler ve [Bölüm 6–7 taslağı](docs/rapor-bolum-6-7.md). [Hipotezler](docs/deney-hipotezleri.md) deneyden önce yazıldı; 3. kişinin yerel hipotez belgesiyle uyumu ekipçe kontrol edilmeli. |
| 5 | Görev 8 ve 10: failover, paket ve final kabul | `scripts/exp_failover.sh`, `failover_probe.py`, `analyze_failover.py`, `06_final_check.sh`, `package.sh`, `package_zip.py`; 3 tekrarlı gerçek `app1` kesinti verisi (270/270 başarılı, 353 ms geçiş, 2,25 s toparlanma), grafik, [Bölüm 8 taslağı](docs/rapor-bolum-8.md), canlı final kabul (**30 PASS / 0 FAIL**) ve doğrulanmış zip paketleme. Final `rapor.pdf` ve video sonrası son paket alınacak. |

Bu belge kişisel katkı imzası yerine modül sorumluluğunu gösterir. İsimler ve gerçek çalışma saatleri ekip üyelerince final teslimden önce eklenmelidir. Yerel tutulması istenen dört çalışma belgesi Git'e yüklenmez.
