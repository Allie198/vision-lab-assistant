# 0007. Makale grafiği Apache AGE ile aynı Postgres'te

- Durum: Kabul
- Tarih: 2026-12-12

## Bağlam

Makaleler arasındaki bağlar (ortak yazar, içerik benzerliği) "ilgili makaleler" ve GraphRAG için gerekiyor. Bu bağlar üzerinde 2 adımlı sorgular yapılacak. Grafik, gizli makaleleri de içerecek; bu yüzden gizlilik kuralı (ADR-0006) burada da tutmalı.

## Karar

- Grafik, Apache AGE eklentisiyle aynı PostgreSQL'de, `lab_graph` adıyla duruyor. Sorgular Cypher ile yazılıyor.
- `db` imajı `pgvector/pgvector:pg17` üstüne PostgreSQL apt deposundaki `postgresql-17-age` paketini ekler (`db/Dockerfile`). `shared_preload_libraries=age` ile açılır.
- **Düğümler:** `Paper {pid}` ve `Author {key}`. `key`, yazar adının normalize edilmiş halinin sha256 özetinin ilk 32 karakteri.
- **Bağlar:**
  - `WROTE`: yazardan makaleye.
  - `SIMILAR {w}`: her makaleden, ortalama vektörü (`papers.embedding`, parçalarının ortalaması) en yakın 5 makaleye.
- **Güncelleme:** makale eklenince ve silinince grafik güncellenir. Grafik hatası ana işlemi bozmaz. Toptan yeniden kurma: `POST /api/graph/rebuild` (yönetici).
- **Gizlilik kuralları:**
  1. Grafikte metin yok; sadece kimlikler var.
  2. Her sorgu, kişinin RLS altında görebildiği kimlik listesiyle sınırlanır. İki adımlı yolun ara makalesi de bu listede olmalı.
  3. Sonuçların başlık ve yazarları RLS altında okunur.
  4. Cypher metnine sadece `int()` ile üretilmiş kimlikler, `round()` ile üretilmiş sayılar ve onaltılık anahtarlar girer.

## Gerekçe ve alternatifler

- **Neo4j:**
  - Community sürümünde rol tabanlı erişim ve alt grafik yetkisi yok. Gizliliği yine uygulama sağlamak zorunda kalırdı.
  - İkinci bir veritabanı, ikinci bir yedek ve iki sistem arasında senkron gerektirir.
  - Bu ölçekte (binlerce makale) ek bir yarar sağlamıyor.
- **Düz SQL ile özyinelemeli sorgu:** mümkün, ama 2+ adımlı ve çok türlü bağlarda Cypher çok daha okunur.
- **Grafiği hiç tutmamak, her seferinde hesaplamak:** benzerlik için her istekte bütün vektörleri taramak gerekirdi.

## Sonuçlar

- **Sürüm riski:** Postgres 17 için apt deposunda şu an sadece `1.7.0~rc0` (aday sürüm) var. Kararlı bir sürüm çıkınca `db/Dockerfile`'daki sabit sürüm güncellenmeli.
- AGE fonksiyonları `ag_catalog`'un `search_path`'te olmasını ister. Grafik bağlantıları bunu işlem başında ayarlar (`postgres_graph.py`).
- AGE tabloları RLS altında değil. Grafiğe yeni bir düğüm türü ya da özellik eklenirse, bu belgedeki gizlilik kuralları tekrar gözden geçirilmeli.
- Yazar adı özeti tuzsuzdur. Veritabanını okuyabilen biri belirli bir adın grafikte olup olmadığını deneyebilir. Veritabanını okuyabilen biri zaten her şeyi okuyabildiği için bu kabul edildi.
- Testler: `backend/tests/test_graph.py`.
