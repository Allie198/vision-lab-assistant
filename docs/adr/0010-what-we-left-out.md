# 0010. Bilerek yapılmayanlar

- Durum: Kabul
- Tarih: 2026-12-12

## Bağlam

Uygulama bir lab için, tek sunucuda. Her eksik bir karar sonucu; sonradan gelen biri bunların unutulduğunu sanmamalı.

## Karar

Şunlar bilerek yapılmadı:

| Yok | Neden | Gerekirse |
|---|---|---|
| Bildirim (e-posta, push) | E-posta sunucusu yok; grup akışı yeterli | Akış sorgusundan günlük özet |
| Şifre sıfırlama | E-posta yok | Yönetici elle sıfırlar (OPERATIONS.md); ya da İTÜ SSO |
| İki adımlı giriş | Sadece yerelde ve davetle açık | Ağa açılınca TOTP |
| İş kuyruğu | Makale ekleme bu ölçekte istek içinde bitiyor | Büyük toplu eklemede bir işçi süreci |
| Vektör indeksi (HNSW) | Sıralı tarama bu ölçekte hızlı | Parça sayısı milyonu geçince |
| Varlık grafiği, topluluk özetleri | ADR-0008 | GraphRAG'in sonraki adımları |
| arXiv kataloğunun grafiği | Kapsam: lab'in kendi kütüphanesi | Ayrı bir şema, kişiye bağlı olmayan veri |
| Komut çalıştırma, MCP aracı (izleme) | ADR-0004 | Eski platformdan alınabilir |
| Mobil uygulama | Web arayüzü 375 px'te çalışıyor | — |

## Sonuçlar

Bu listeden bir şey yapılmaya başlanınca o satır kaldırılır ve kendi ADR'si yazılır.
