# Görev 6–7 deney hipotezleri

Yazılma zamanı: 2026-12-27T01:21:18+03:00. Bu dosya pilot ve resmî koşulardan önce yazıldı; SHA-256 özeti her deney
grubunun `manifest.json` dosyasına kaydedilir. Sonuçlar görüldükten sonra değiştirilmez.

Bir hipotez yalnız bütün ölçütleri sağlanırsa "desteklendi" sayılır. Sağlanmayan ölçüt olduğu gibi raporlanır.
Ortalama, üç tekrarın sonuçlarının ortalamasıdır; p95 sıralı n ölçümde ceil(0,95 × n) sırasındaki değerdir.

## H1 — HTTP: %1 paket kaybı tipik gecikmeyi değil, en uçtaki gecikmeyi bozar

Gerekçe: Kalıcı bağlantıda her küçük istek yaklaşık bir veri paketiyle gider. %1 kayıp 100 istekten
yaklaşık birini etkiler ve p95'in dışında bıraktığı %5'lik kuyrukta kalır. Kaybolan paketi TCP yeniden
gönderir; Linux'ta yeniden iletim bekleme süresinin alt sınırı 200 ms olduğu için o istek belirgin gecikir.

| Ölçüt | Koşul |
|---|---|
| H1a | P1 ortalama medyanı, P0 ortalama medyanından 45–60 ms yüksek |
| H1b | P2 ve P1 ortalama medyanları arasındaki mutlak fark < 10 ms |
| H1c | P2 ve P1 ortalama p95 değerleri arasındaki mutlak fark < 10 ms |
| H1d | P2'nin 300 isteğindeki en yüksek süre, P1'dekinden en az 150 ms fazla |
| H1e | Başarı oranı üç profilin bütün tekrarlarında %100 |

## H2 — MQTT: TCP yeniden iletimi nedeniyle %1 paket kaybı mesaj kaybına dönüşmez

Gerekçe: QoS 0 uygulama düzeyinde onay kullanmaz, ancak TCP bağlantısı açık kaldıkça kayıp paketler
yeniden gönderilir. Bu nedenle QoS 1'in teslim üstünlüğü bu profilde görünmemelidir; kayıp gecikmeye yansır.

| Ölçüt | Koşul |
|---|---|
| H2a | P2'de QoS 0 ve QoS 1 için ortalama benzersiz teslim oranı ayrı ayrı ≥ %99 |
| H2b | P2'de (QoS 1 − QoS 0) ortalama teslim farkı < 0,5 puan |
| H2c | P2'de hem QoS 0 hem QoS 1 koşularında 200 ms üstünde gecikmeli en az bir mesaj var |
| H2d | P1'de hiçbir QoS'ta 200 ms üstünde gecikmeli mesaj yok |
