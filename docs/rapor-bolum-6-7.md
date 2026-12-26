# Rapor Bölüm 6–7 taslağı — Ağ bozulması deneyleri

Tablolar `scripts/report.py` ile ham verinin özetinden yazılır. Yorumlar aşağıdaki deney gruplarına aittir; deney yeniden yapılırsa yorumlar da gözden geçirilmelidir.

<!-- BEGIN:veri -->
| Alan | Değer |
| --- | --- |
| HTTP grubu | `results/raw/http/20261227T013050/`, başlangıç 2026-12-27T01:30:50+03:00 |
| MQTT grubu | `results/raw/mqtt/20261227T013556/`, başlangıç 2026-12-27T01:35:57+03:00 |
| Ortam | Ubuntu 22.04.5 LTS, Linux 6.8.0-163-generic, Docker 29.10.2, Compose 5.8.1 |
| Hipotez dosyası özeti | `c58a9898a143dfb5…` (iki grupta aynı) |
| Depodaki bütün gruplar | http 20261227T013050 (tam, 9 koşu); mqtt 20261227T013556 (tam, 18 koşu) |
<!-- END:veri -->

## 6. Deney yöntemi ve metrikler

### 6.1 Hipotezler

İki hipotez ve sayısal ölçütleri, pilot dahil bütün koşulardan önce [deney-hipotezleri.md](deney-hipotezleri.md) dosyasına yazıldı. Dosyanın SHA-256 özeti her deney grubunun manifestindedir.

- **H1 (HTTP):** %1 paket kaybı tipik gecikmeyi değil, en uçtaki gecikmeyi bozar.
- **H2 (MQTT):** TCP yeniden iletimi nedeniyle %1 paket kaybı mesaj kaybına dönüşmez.

### 6.2 Ağ profilleri

| Profil | Çıkış kuralı | Amaç |
|---|---|---|
| P0 | netem yok | referans |
| P1 | `delay 50ms` | gecikmenin etkisi |
| P2 | `delay 50ms loss 1%` | gecikme ve kayıp |

`scripts/netem.sh` kuralı yalnız çıkış yönüne ekler: HTTP deneyinde client1'in `users` arayüzüne, MQTT deneyinde sensor1 ve sensor2'nin `devices` arayüzlerine. Arayüz adı sabit yazılmaz, hedefe giden rotadan bulunur. Dönüş yönü geciktirilmediği için P1, RTT'yi yaklaşık 50 ms artırır. NET_ADMIN yetkisi yalnız bu üç konteynerdedir.

Her koşu aynı sırayı izler: eski kuralı kaldır, ping, profili uygula, qdisc çıktısını kaydet, ping, ölçüm, qdisc sayaçlarını kaydet, kuralı kaldır, ping. Profil sırası tekrarlar arasında döner (P0-P1-P2, P1-P2-P0, P2-P0-P1). Makine yükündeki yavaş bir değişim böylece tek profile binmez.

### 6.3 HTTP deneyi

client1, `https://portal.g02.test/ping` adresine her tekrarda 10 ısınma ve ardından 100 ölçüm isteği gönderir. İstekler ardışıktır, aralarında 200 ms beklenir, timeout 5 saniyedir. Sürüm HTTP/1.1'dir; CA zinciri ve sunucu adı doğrulanır.

Bütün profillerde koşu başına **tek kalıcı bağlantı** kullanılır. DNS, TCP ve TLS maliyeti ilk ısınma isteğinde kalır, ölçülen süre yalnız istek ve yanıtı kapsar. Bağlantı koparsa yenisi açılır ve kayda geçer; 900 ölçüm isteğinde bu hiç olmadı.

Bir istek ancak 200 durum kodu, HTTP/1.1 ve beklenen gövde birlikte gelirse başarılı sayılır.

### 6.4 MQTT deneyi

Üç profil × iki QoS × üç tekrar, toplam 18 koşu yapıldı. Her koşuda iki sensör saniyede bir mesajla 120'şer mesaj yayımladı. Collector yayından önce QoS 1 ile aboneydi, yayın bitince 15 saniye daha beklendi. Retain kapalı, Clean Start açık, oturum süresi 0'dır. Sensörlerin sürekli canlı yayını deney boyunca kapatıldı.

Gönderici her mesaj için bir JSONL kaydı, collector her teslim için bir CSV satırı yazar. İki taraf deney kimliği, sensör ve sıra numarasıyla eşleştirilir.

### 6.5 Metrikler

| Metrik | Tanım |
|---|---|
| HTTP başarı oranı | başarılı yanıt / toplam deneme × 100; timeout ve hatalar paydada kalır |
| MQTT benzersiz teslim | alınan benzersiz (deney, sensör, seq) / göndericinin ürettiği mesaj × 100 |
| Yinelenen | alınan satır − benzersiz mesaj |
| MQTT gecikmesi | `recv_at − sent_at`, ilk teslim için; bütün konteynerler aynı ana makine saatini kullanır |
| p95 | sıralı n ölçümde ceil(0,95 × n) sırasındaki değer |

Her tekrar ayrı hesaplanır, sonra üç tekrarın ortalaması ve min–maks aralığı verilir.

## 7. Sonuçlar

### 7.1 Profillerin doğrulanması

<!-- BEGIN:netem -->
| Deney | Profil | Servis | Koşu | Ping önce (ms) | Ping etkinken (ms) | Ping sonra (ms) | netem'e giren paket | netem'in düşürdüğü |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| HTTP | P0 | client1 | 3 | 0,050 | 0,049 | 0,050 | — | — |
| HTTP | P1 | client1 | 3 | 0,046 | 50,114 | 0,048 | 684 | 0 (%0,00) |
| HTTP | P2 | client1 | 3 | 0,042 | 50,084 | 0,045 | 691 | 10 (%1,45) |
| MQTT | P0 | sensor1 | 6 | 0,050 | 0,050 | 0,053 | — | — |
| MQTT | P0 | sensor2 | 6 | 0,050 | 0,050 | 0,053 | — | — |
| MQTT | P1 | sensor1 | 6 | 0,053 | 50,109 | 0,054 | 1173 | 0 (%0,00) |
| MQTT | P1 | sensor2 | 6 | 0,052 | 50,139 | 0,053 | 1173 | 0 (%0,00) |
| MQTT | P2 | sensor1 | 6 | 0,052 | 50,132 | 0,052 | 1182 | 10 (%0,85) |
| MQTT | P2 | sensor2 | 6 | 0,052 | 50,111 | 0,057 | 1186 | 15 (%1,26) |
<!-- END:netem -->

P1 ve P2 etkinken ping yaklaşık 50 ms arttı, kural kaldırılınca her koşuda eski değerine döndü. Düşen paket sayısı ölçüm penceresindeki `tc` sayaç farkıdır, HTTP'de ısınma isteklerini de kapsar. P2'de gerçekleşen kayıp %1'in biraz üstünde veya altında kalabilir: netem her paket için ayrı rastgele karar verir ve örnek küçüktür.

### 7.2 HTTP

<!-- BEGIN:http_ozet -->
| Profil | Başarı % ort. (min–maks) | Medyan ms ort. (min–maks) | p95 ms ort. (min–maks) | 300 istekte en yüksek (ms) | > 200 ms |
| --- | --- | --- | --- | --- | --- |
| P0 | 100,00 (100,00–100,00) | 1,12 (0,95–1,20) | 1,45 (1,39–1,52) | 41,72 | 0 |
| P1 | 100,00 (100,00–100,00) | 50,97 (50,89–51,12) | 51,40 (51,13–51,75) | 92,03 | 0 |
| P2 | 100,00 (100,00–100,00) | 51,09 (50,84–51,33) | 51,56 (51,01–51,89) | 308,52 | 5 |
<!-- END:http_ozet -->

![HTTP p95](../results/figures/http_p95.png)

![HTTP başarı oranı](../results/figures/http_basari.png)

P1, medyanı 1,1 ms'den 51,0 ms'ye çıkardı. Artış (49,9 ms) eklenen tek yönlü gecikmeye eşittir, çünkü kalıcı bağlantıda her istek için bir gidiş-dönüş yeterlidir. Her istekte yeni bağlantı açılsaydı TCP ve TLS el sıkışmaları da gecikirdi. Bunu ilk ısınma isteğinde görüyoruz: P1'de yaklaşık 156 ms sürdü.

P2'nin medyanı ve p95'i P1 ile neredeyse aynıdır. Yalnız bu iki sayıya bakılsaydı %1 kaybın etkisiz olduğu sanılırdı. Fark kuyruktadır: P2'de 300 istekten 5'i 300 ms'yi aştı, P1'de en yüksek süre 92 ms oldu. Hiçbir istek başarısız olmadı veya zaman aşımına uğramadı.

<!-- BEGIN:http_kosular -->
| Profil | Tekrar | Başarılı/İstek | Timeout | Diğer hata | Medyan (ms) | p95 (ms) | En yüksek (ms) | > 200 ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P0 | 1 | 100/100 | 0 | 0 | 0,95 | 1,52 | 41,29 | 0 |
| P0 | 2 | 100/100 | 0 | 0 | 1,20 | 1,43 | 41,70 | 0 |
| P0 | 3 | 100/100 | 0 | 0 | 1,20 | 1,39 | 41,72 | 0 |
| P1 | 1 | 100/100 | 0 | 0 | 50,91 | 51,13 | 90,73 | 0 |
| P1 | 2 | 100/100 | 0 | 0 | 50,89 | 51,32 | 52,08 | 0 |
| P1 | 3 | 100/100 | 0 | 0 | 51,12 | 51,75 | 92,03 | 0 |
| P2 | 1 | 100/100 | 0 | 0 | 50,84 | 51,01 | 304,86 | 1 |
| P2 | 2 | 100/100 | 0 | 0 | 51,33 | 51,89 | 305,99 | 3 |
| P2 | 3 | 100/100 | 0 | 0 | 51,11 | 51,78 | 308,52 | 1 |
<!-- END:http_kosular -->

### 7.3 MQTT

<!-- BEGIN:mqtt_ozet -->
| Profil/QoS | Teslim % ort. (min–maks) | Yinelenen ort. | Medyan ms ort. (min–maks) | p95 ms ort. (min–maks) | 720 mesajda en yüksek (ms) | > 200 ms |
| --- | --- | --- | --- | --- | --- | --- |
| P0/QoS0 | 100,00 (100,00–100,00) | 0,00 | 0,62 (0,53–0,78) | 1,00 (0,84–1,31) | 40,87 | 0 |
| P0/QoS1 | 100,00 (100,00–100,00) | 0,00 | 0,68 (0,58–0,78) | 0,98 (0,82–1,31) | 40,90 | 0 |
| P1/QoS0 | 100,00 (100,00–100,00) | 0,00 | 50,60 (50,59–50,63) | 51,19 (51,16–51,25) | 90,25 | 0 |
| P1/QoS1 | 100,00 (100,00–100,00) | 0,00 | 50,59 (50,54–50,62) | 51,09 (50,99–51,14) | 89,62 | 0 |
| P2/QoS0 | 100,00 (100,00–100,00) | 0,00 | 50,60 (50,59–50,62) | 51,07 (50,92–51,15) | 357,06 | 10 |
| P2/QoS1 | 100,00 (100,00–100,00) | 0,00 | 50,61 (50,59–50,63) | 51,12 (50,97–51,20) | 308,50 | 6 |
<!-- END:mqtt_ozet -->

![MQTT teslim oranı](../results/figures/mqtt_teslim.png)

![MQTT p95 gecikmesi](../results/figures/mqtt_p95.png)

18 koşuda üretilen 4320 mesajın tamamı collector'a ulaştı, yinelenen mesaj görülmedi. P2'de sensörlerin çıkışında 25 paket düştü ama hiçbir mesaj kaybolmadı. Bu koşullarda QoS 1, QoS 0'a göre teslim üstünlüğü sağlamadı; medyan ve p95 gecikmeleri de aynı düzeydedir.

P2'de 200 ms'yi aşan mesaj sayısı QoS 0'da 10, QoS 1'de 6'dır. Bu fark QoS 1'in daha hızlı olduğunu göstermez. QoS 0'da 10, QoS 1'de 15 paket düştü. QoS 1'de sensör, brokerın PUBACK'lerine karşılık fazladan TCP onay paketi gönderir (koşu başına yaklaşık 254 paket, QoS 0'da 137). Düşen paketlerin bir bölümü muhtemelen bu onaylardı ve mesajı geciktirmedi; hangi paketin düştüğü yakalanmadığı için bu bir çıkarımdır. Sayılar da küçüktür ve rastgele kayba bağlıdır.

<!-- BEGIN:mqtt_kosular -->
| Profil | QoS | Tekrar | sensor1 | sensor2 | Teslim % | Yinelenen | Medyan (ms) | p95 (ms) | En yüksek (ms) | > 200 ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P0 | 0 | 1 | 120/120 | 120/120 | 100,00 | 0 | 0,53 | 0,84 | 40,72 | 0 |
| P0 | 0 | 2 | 120/120 | 120/120 | 100,00 | 0 | 0,55 | 0,84 | 40,87 | 0 |
| P0 | 0 | 3 | 120/120 | 120/120 | 100,00 | 0 | 0,78 | 1,31 | 1,43 | 0 |
| P0 | 1 | 1 | 120/120 | 120/120 | 100,00 | 0 | 0,78 | 1,31 | 1,85 | 0 |
| P0 | 1 | 2 | 120/120 | 120/120 | 100,00 | 0 | 0,58 | 0,83 | 40,90 | 0 |
| P0 | 1 | 3 | 120/120 | 120/120 | 100,00 | 0 | 0,68 | 0,82 | 1,36 | 0 |
| P1 | 0 | 1 | 120/120 | 120/120 | 100,00 | 0 | 50,59 | 51,17 | 89,40 | 0 |
| P1 | 0 | 2 | 120/120 | 120/120 | 100,00 | 0 | 50,59 | 51,16 | 90,25 | 0 |
| P1 | 0 | 3 | 120/120 | 120/120 | 100,00 | 0 | 50,63 | 51,25 | 89,26 | 0 |
| P1 | 1 | 1 | 120/120 | 120/120 | 100,00 | 0 | 50,54 | 50,99 | 88,80 | 0 |
| P1 | 1 | 2 | 120/120 | 120/120 | 100,00 | 0 | 50,62 | 51,14 | 86,79 | 0 |
| P1 | 1 | 3 | 120/120 | 120/120 | 100,00 | 0 | 50,62 | 51,14 | 89,62 | 0 |
| P2 | 0 | 1 | 120/120 | 120/120 | 100,00 | 0 | 50,59 | 50,92 | 309,83 | 3 |
| P2 | 0 | 2 | 120/120 | 120/120 | 100,00 | 0 | 50,61 | 51,15 | 313,00 | 3 |
| P2 | 0 | 3 | 120/120 | 120/120 | 100,00 | 0 | 50,62 | 51,14 | 357,06 | 4 |
| P2 | 1 | 1 | 120/120 | 120/120 | 100,00 | 0 | 50,63 | 51,20 | 304,60 | 1 |
| P2 | 1 | 2 | 120/120 | 120/120 | 100,00 | 0 | 50,63 | 51,20 | 306,91 | 1 |
| P2 | 1 | 3 | 120/120 | 120/120 | 100,00 | 0 | 50,59 | 50,97 | 308,50 | 4 |
<!-- END:mqtt_kosular -->

### 7.4 Kayıp neden yaklaşık 300 ms olarak görünüyor?

![Gecikme dağılımı](../results/figures/gecikme_dagilimi.png)

P2'de geciken istek ve mesajların çoğu 304–313 ms arasındadır. Seyrek trafikte kaybın ardından gelen paket olmadığı için hızlı yeniden iletim tetiklenmez, TCP zamanlayıcısı beklenir. Linux'ta bu süre RTT (yaklaşık 50 ms) ile en az 200 ms'lik payın toplamıdır, yani yaklaşık 250 ms. Yeniden gönderilen paket netem'de 50 ms daha bekler ve toplam 300 ms'ye ulaşır. Bu açıklama sayılarla uyumludur, ancak paket yakalamasıyla ayrıca doğrulanmadı.

### 7.5 Hipotezlerin değerlendirilmesi

<!-- BEGIN:hipotezler -->
| Ölçüt | Koşul | Gözlenen | Karar |
| --- | --- | --- | --- |
| H1a | P1 − P0 medyan farkı 45–60 ms | 49,86 ms | sağlandı |
| H1b | P2 ile P1 medyanlarının mutlak farkı < 10 ms | +0,12 ms | sağlandı |
| H1c | P2 ile P1 p95 değerlerinin mutlak farkı < 10 ms | +0,16 ms | sağlandı |
| H1d | P2 − P1 en yüksek süre farkı ≥ 150 ms | +216,49 ms | sağlandı |
| H1e | Bütün tekrarlarda başarı %100 | en düşük %100,00 | sağlandı |
| **H1** |  |  | **desteklendi** |
| H2a | P2 teslim oranı iki QoS'ta da ≥ %99 | QoS 0: %100,00, QoS 1: %100,00 | sağlandı |
| H2b | P2 teslim farkı (QoS 1 − QoS 0) < 0,5 puan | +0,00 puan | sağlandı |
| H2c | P2'de iki QoS'ta da > 200 ms mesaj var | QoS 0: 10, QoS 1: 6 mesaj | sağlandı |
| H2d | P1'de > 200 ms mesaj yok | QoS 0: 0, QoS 1: 0 mesaj | sağlandı |
| **H2** |  |  | **desteklendi** |
<!-- END:hipotezler -->

**H1 desteklendi.** %1 kayıp medyanı ve p95'i 10 ms'den az değiştirdi, en yüksek süreyi 216 ms artırdı. Her tekrarda en çok 3 istek 200 ms'yi aştı. p95 en yavaş 5 isteği dışarıda bıraktığı için bunları göstermez. Kayıplı ağda p95'in yanında en yüksek değer veya sınır aşım sayısı da verilmelidir.

**H2 desteklendi.** Paket kaybı ile mesaj kaybı aynı şey değildir. Bağlantı açık kaldıkça TCP kaybı onarır, uygulama yalnız gecikme görür. QoS 1'in yararı burada ölçülmeyen durumlarda beklenir: bağlantının kopması veya brokerın yeniden başlaması. Sonuç "QoS 1 gereksizdir" diye genellenemez.

### 7.6 Sınırlılıklar

- **Gözlenmeyen kayıp sıfır demek değildir.** P2'de QoS başına 720 mesajda kayıp görülmedi. Bağımsız kayıp varsayımıyla bu, gerçek oranın %95 güvenle yaklaşık %0,4'ün altında olduğunu söyler.
- **Netem dışı +40 ms gecikmeler var.** HTTP'de P0'ın her tekrarında bir istek yaklaşık 41 ms sürdü; P1 ve P2'de de 90 ms civarında benzer istekler var. MQTT'de 26 mesajda aynı etki görüldü ve hepsi, o saniyede ikinci sırada yayın yapan sensörün mesajıydı. Bu, küçük yazmaların önceki onayı beklemesiyle (Nagle ve gecikmeli ACK) uyumludur; paket yakalamasıyla doğrulanmadı. p95'i etkilemedi, bütün profillerde görüldü ve veriden çıkarılmadı.
- **Hipotezlerin kaynağı.** Bu iki hipotez 4. kişinin payında yazıldı. 3. kişinin daha önce hazırladığı yerel hipotez belgesi depoda olmadığı için burada sınanmadı; final raporda hangilerinin kullanılacağına ekip karar vermelidir.
- **Tek makine, tek gün.** Deney sırasında aynı bilgisayarda ilgisiz başka konteynerler de çalışıyordu. HTTP deneyi sırasında sensörlerin canlı yayını kendi ağlarında sürüyordu.
- **Sonuçlar bu trafik biçimine özgüdür.** Küçük, seyrek ve ardışık iletiler ölçüldü. Büyük aktarım, yüksek eşzamanlılık veya daha yüksek kayıp oranı farklı davranabilir.
- **Kayıp yalnız çıkış yönündedir.** Yanıt ve onay yönündeki kayıp denenmedi.

### 7.7 Yeniden üretme

```bash
./scripts/up.sh
./scripts/exp_http.sh && ./scripts/exp_mqtt.sh
runtime/venv/bin/python scripts/analyze.py && python3 scripts/report.py
```

Yalnız teslim edilen veriden grafik üretmek için son satır yeterlidir. Ham kayıtlar `results/raw/`, `tc` ve `ping` çıktıları `evidence/netem/` altındadır.

Yapay zekâ desteği: Görev 6–7'nin deney ve analiz betikleri, hipotez taslağı ve bu bölümün metni Claude Code ile hazırlandı. Ölçümler ekip bilgisayarında gerçek koşulardan alındı.
