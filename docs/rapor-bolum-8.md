# Rapor Bölüm 8 taslağı — Sunucu kesintisi (failover) ve final kabul

Bu bölüm, `results/raw/failover/20261228T222151/` deney grubunun gerçek ölçümleri ile `evidence/tests/06_final_check_20261228T224603.log` canlı final kabul kaydına dayanır.

| Alan | Değer |
| --- | --- |
| Failover grubu | `results/raw/failover/20261228T222151/`, başlangıç `2026-12-28T22:21:51+03:00` |
| Ortam | Ubuntu 24.04.5 LTS, Linux 6.6.114.1-microsoft-standard-WSL2, Docker 29.10.2, Compose 5.8.1 |
| Caddy yapılandırması | `config/caddy/Caddyfile` (`sha256: 6d26076973e0f3ea…`) |
| Final kabul kaydı | `evidence/tests/06_final_check_20261228T224603.log` (**30 PASS / 0 FAIL**) |

## 8.1 Yük dağıtımı, sağlık kontrolü ve deney yöntemi

`proxy` (Caddy 2.8.4) `portal.g02.test` üzerindeki HTTPS/1.1 isteklerini `backend` ağındaki `app1:8080` ve `app2:8080` örneklerine şu kurallarla dağıtır (`config/caddy/Caddyfile`):

- **Yük dağıtımı ve yeniden deneme:** `lb_policy round_robin`, `lb_try_duration 500ms`, `lb_try_interval 50ms`, `transport http { dial_timeout 300ms }`.
- **Aktif sağlık kontrolü:** `/health` uç noktasına her `1 s` aralıkla, `500 ms` zaman aşımıyla HTTP 200 denetimi; `health_fails 1` (ilk hatada sağlıksız), `health_passes 2` (iki ardışık başarıda yeniden sağlıklı).
- **Pasif sağlık kontrolü:** Gerçek istemci isteğinde hata alan arka uç `max_fails 1` ile `fail_duration 5s` süreyle devre dışı bırakılır.

`scripts/exp_failover.sh` temiz ağda (`P0`, `client1` üzerinde netem yok) **3 bağımsız tekrar** çalıştırır. Her tekrar başlamadan önce `app1` ve `app2` konteynerlerinin `healthy` olduğu ve Caddy'nin ikisine de yönlendirme yaptığı doğrulanır. Ardından `client1` içinden `scripts/failover_probe.py` ile `https://portal.g02.test/ping` adresine yerel CA doğrulamasıyla 90 saniye boyunca **1 Hz** (istek başı 1 s timeout) istek gönderilir:

1. **Kesinti öncesi (`0–30 s`):** Normal `round_robin` çalışması.
2. **Kesinti (`t = 30 s`):** `docker compose stop app1` çalıştırılır ve `app1` 30 saniye kapalı kalır.
3. **Toparlanma (`t = 60 s`):** `docker compose start app1` çalıştırılır ve `app1`'in yeniden trafik almaya dönmesi `t = 90 s` sonuna kadar izlenir.

## 8.2 Ölçüm sonuçları

![app1 kesinti ve toparlanma zaman çizelgesi](../results/figures/failover_timeline.png)

### Tekrar bazlı sonuçlar

| Tekrar | Toplam başarılı | Kesinti öncesi (`app1`/`app2`, medyan) | Kesinti (`app1`/`app2`, hata, medyan, maks) | Toparlanma (`app1`/`app2`, medyan) | `app1` dönüş (`start` komutundan / `start` bitiminden) |
| --- | --- | --- | --- | --- | --- |
| 1 | 90/90 (%100) | 15 / 15 (1,45 ms) | 0 / 30, 0 hata, 1,53 ms, **2,29 ms** | 14 / 16 (1,16 ms) | **2,24 s** (1,99 s) |
| 2 | 90/90 (%100) | 15 / 15 (1,31 ms) | 0 / 30, 0 hata, 1,02 ms, **353,10 ms** | 14 / 16 (0,96 ms) | **2,26 s** (2,03 s) |
| 3 | 90/90 (%100) | 15 / 15 (0,91 ms) | 0 / 30, 0 hata, 0,96 ms, **352,75 ms** | 14 / 16 (0,93 ms) | **2,25 s** (1,98 s) |

### Üç tekrarın özeti

| Ölçüt | Ortalama (min–maks) |
| --- | --- |
| Toplam başarı oranı (270 istek) | **%100,00** (%100,00–%100,00), **0 hata, 0 timeout** |
| Kesinti öncesi medyan / p95 gecikme | 1,22 ms (0,91–1,45) / 2,28 ms (1,13–3,07) |
| Kesinti dönemi medyan / p95 gecikme | 1,17 ms (0,96–1,53) / 1,96 ms (1,34–2,28) |
| Kesinti dönemi en yüksek gecikme | 236,05 ms (2,29–353,10) |
| Kesinti tamamlandıktan sonra `app1` yanıtı | **0** (üç tekrarda toplam) |
| `app1` toparlanma süresi (`start` komutundan ilk `app1` yanıtına) | **2,25 s** (2,24–2,26 s) |
| `app1` toparlanma süresi (`start` bitiminden ilk `app1` yanıtına) | **2,00 s** (1,98–2,03 s) |

## 8.3 Teknik yorum ve sınırlılıklar

- **Kesinti anında sıfır hata ve 353 ms geçiş sıçraması:** Üç tekrarda 270 isteğin tamamı HTTP 200 döndü. Tekrar 1'de `stop app1` sonrası ilk istek doğrudan `app2`'ye denk geldiği için en yüksek süre 2,29 ms kaldı. Tekrar 2 ve 3'te ise `t = 30 s` hemen sonrasındaki istek önce durdurulan `app1`'e yönlendi. Proxy logları (`evidence/failover/20261228T222151/*_proxy.log`), durdurulan `app1` adının Docker Desktop/WSL2 gömülü DNS'inde anında `NXDOMAIN` dönmek yerine `dial tcp: lookup app1: i/o timeout` verdiğini göstermektedir. `Caddyfile` içindeki `dial_timeout 300ms` bağlantıyı 300 ms'de kesmiş, `lb_try_interval 50ms` beklemenin ardından `lb_try_duration 500ms` bütçesi içinde `app2`'de yeniden deneyerek **353,10 ms** ve **352,75 ms** sürede başarılı yanıt döndürmüştür. Ardından aktif sağlık kontrolü `app1`'i sağlıksız işaretlediği için kesintinin geri kalanında gecikme tekrar ~1 ms düzeyine inmiştir.
- **Tutarlı toparlanma süresi:** `docker compose start app1` tamamlandıktan sonra `app1`'in yeniden trafik almaya başlaması üç tekrarda da **1,98–2,03 s** (`start` komutundan itibaren **2,24–2,26 s**) sürdü. Bu süre, Caddy aktif sağlık kontrolünün `health_interval 1s` × `health_passes 2` (iki ardışık HTTP 200 `/health` yanıtı) kuralıyla doğrudan örtüşür.
- **Sınırlılık — yüksek erişilebilirlik (HA) değil, arka uç failover'ı:** Bu düzenek yalnız uygulama katmanındaki tek sunucu kesintisini (`app1` veya `app2`) maskeler. `proxy` (Caddy) ve `broker` (Mosquitto) tekil konteynerlerdir; ters vekil durursa portal erişilemez olur.

## 8.4 Final kabul ve paketleme doğrulaması

Canlı Docker ortamında `./scripts/tests/06_final_check.sh --skip-pdf` koşusu **30 PASS / 0 FAIL** ile tamamlandı (`evidence/tests/06_final_check_20261228T224603.log`). Bu koşu; zorunlu 38 proje dosyasını, `compose.yaml`/`Caddyfile`/`mosquitto.conf` güvenlik kurallarını, CRLF ve güvensiz `curl` (`-k`) yasağını, Git sır sızıntısı taramasını, `report.py --check` uyumunu, failover özet/grafik bütünlüğünü, tüm Python/IoT/kabuk birim testlerini, 9 servisin sağlığını ve `01_http_tls` → `05_captures` canlı kabul testlerinin tamamını doğrulamıştır.

Teslim paketi betiği (`./scripts/package.sh --allow-missing-pdf`) statik ön kontrol (**21 PASS / 0 FAIL**) sonrasında 243 dosyayı `0,90 MiB` boyutunda zip ve `.sha256` olarak üretmiş; `.env`, `runtime/`, `__pycache__/` ve canlı `mqtt_messages.csv` yollarını dışladığını arşiv içi CRC ve yasaklı yol taramasıyla doğrulamıştır. Final `rapor.pdf` derlendikten sonra aynı iki komut bayraksız (`./scripts/tests/06_final_check.sh` ve `./scripts/package.sh`) yeniden çalıştırılacaktır.

## Video akışı ve savunma notu

Video çekiminin kesinti/sonuç bölümünde önce çalışan 9 servis (`docker compose ps`), ardından kısa canlı failover demosu (`./scripts/exp_failover.sh --repeats 1 --stop-at 15 --start-at 30 --duration 45`, resmî veriyi bozmadan `runtime/demo/` altına yazar) ve sonrasında `results/figures/failover_timeline.png` grafiği üzerinden 353 ms geçiş sıçraması ile 2,25 s toparlanma süresi gösterilebilir. Kapanışta `06_final_check.sh` özeti ve `package.sh` sır dışlama doğrulaması özetlenir. Savunmada *"Bu düzenek arka uç için kesintisiz failover sağlar ama `proxy` tekil olduğu için tam HA kümesi değildir; `dial_timeout 300ms + lb_try_interval 50ms` sayesinde kesinti anındaki ilk istek 500 ms bütçesi içinde `app2`'ye aktarılır; `app1`'in ~2 s sonra dönmesi `health_passes 2` kuralındandır"* noktaları vurgulanmalıdır.
