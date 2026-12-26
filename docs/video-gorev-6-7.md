# Video akışı: ağ bozulması ve grafikler (yaklaşık 2 dakika)

Çekimden önce `./scripts/up.sh` çalışmış olmalı. Tam matris yaklaşık 50 dakika sürdüğü için videoda tek HTTP koşusu canlı gösterilir; bu koşu `runtime/demo/` altına yazılır ve resmî veriyi değiştirmez. Terminal yazı tipi büyük olsun.

| Süre | Ekran | Anlatım |
|---|---|---|
| 0:00–0:35 | Aşağıdaki 1. blok | Kural yalnız client1'in çıkışında. Ping yaklaşık 50 ms artar, 100 ms değil: ters yönde kural yok. NET_ADMIN yalnız client1, sensor1 ve sensor2'de var; client2 reddedilir. |
| 0:35–1:10 | Aşağıdaki 2. blok | 10 ısınma ve 100 ölçüm. Koşu yaklaşık 40 saniye sürer, beklerken `exp_lib.sh` içindeki sıra anlatılabilir: temizle, ping, uygula, ölç, temizle, ping. |
| 1:10–1:50 | `results/figures/gecikme_dagilimi.png`, `http_p95.png`, `mqtt_teslim.png` | Kayıp p95'te değil kuyrukta görünür. TCP yeniden gönderdiği için paket kaybı mesaj kaybı değildir. |
| 1:50–2:00 | `docs/rapor-bolum-6-7.md` hipotez tablosu | Ölçütler deneyden önce yazıldı; tablo ham veriden üretilir. |

```bash
# 1. blok: profil uygulama, doğrulama ve temizleme
docker compose exec -T client1 ping -c 4 proxy
./scripts/netem.sh apply client1 P2
docker compose exec -T client1 ping -c 4 proxy
./scripts/netem.sh show client1
./scripts/netem.sh apply client2 P2      # reddedilmeli
./scripts/netem.sh clear client1
```

```bash
# 2. blok: tek canlı koşu
./scripts/exp_http.sh --profiles P2 --repeats 1
cat runtime/demo/http/*/netem.csv | tail -1
```

## Savunmada sorulabilecekler

- **Koşul değişirse:** `./scripts/netem.sh custom client1 delay 100ms loss 5%`, ardından ping; sonunda `clear`.
- **P1 neden 100 ms değil?** Gecikme yalnız çıkış yönünde. Dönüş paketleri proxy veya broker tarafında geciktirilmez.
- **%1 kayıp neden %1 mesaj kaybı değil?** HTTP ve MQTT burada TCP üstünde çalışır. Kaybolan paketi TCP yeniden gönderir, uygulama yalnız gecikme görür.
- **QoS 1 onayı neyi kanıtlar?** Brokerın mesajı kabul ettiğini. Collector'a ulaştığını CSV gösterir.
- **p95 nasıl hesaplandı?** Sıralı 100 istekte 95. değer, 240 mesajda 228. değer.
