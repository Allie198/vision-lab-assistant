# 0002. Tek veritabanı: PostgreSQL + pgvector; karma arama ve RRF

- Durum: Kabul
- Tarih: 2026-12-11

## Bağlam

Kütüphane binlerce makale ve yüz binlerce parça tutacak. Hem tam terim (yöntem adı, veri seti adı) hem anlam araması gerekiyor. Gizlilik kuralları aramaya da uygulanmalı.

## Karar

- Bütün veri tek PostgreSQL 17'de: makaleler, parçalar, notlar, hesaplar, vektörler (pgvector), grafik (ADR-0007), izleme şeması.
- Kelime araması Postgres tam metin araması (`simple` sözlük, GIN indeksi).
- Anlam araması pgvector kosinüs mesafesi.
- İki sıralama reciprocal rank fusion (RRF, `k=60`) ile birleşir. Her biri 50 aday getirir.
- Parçalar sayfa başına 1200 karakter, 200 karakter örtüşmeli. Sayfa numarası korunur, cevap sayfayı gösterebilsin.

## Gerekçe ve alternatifler

- **Ayrı vektör veritabanı (Qdrant, Weaviate):** ikinci bir sistem, ikinci bir yedek, ve en önemlisi gizlilik kurallarını orada ayrıca uygulamak. RLS bunu tek yerde çözüyor (ADR-0006).
- **Sadece vektör araması:** "ResNet-50", "COCO" gibi tam adlarda zayıf.
- **Puanları ağırlıklı toplamak:** iki puan farklı ölçekte. RRF sadece sıraya bakar, ayar istemez.
- **`simple` sözlük:** makaleler İngilizce, sorular Türkçe olabilir. Dil köklemesi tek dile bağlar; `simple` ikisinde de tutarlı.

## Sonuçlar

- Vektör indeksi (HNSW) henüz yok. Bu ölçekte sıralı tarama yeterince hızlı. Parça sayısı milyonu geçerse `chunks.embedding` üzerine HNSW eklenmeli.
- Vektör sütunları boyutsuz (`vector`). Model değişince farklı boyutlar yan yana durabilir. Sorgular `vector_dims` ile sadece aynı boyuttakileri karşılaştırır.
- Yedek tek `pg_dump` ile alınır (OPERATIONS.md).
