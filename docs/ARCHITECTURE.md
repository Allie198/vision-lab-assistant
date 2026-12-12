# Mimari

İTÜ Vision Lab Assistant tek bir laboratuvarın tek sunucusunda çalışır. Kullanıcı sayısı onlarla, makale sayısı binlerle ölçülür. Tasarım bu ölçeğe göre seçildi: tek veritabanı, tek backend süreci, yerel modeller.

## Parçalar

```
 tarayıcı ──► frontend (nginx, :4400) ──/api──► backend (FastAPI)
                                                 │  │  │
                       ┌─────────────────────────┘  │  └──────────────► Ollama (sohbet + embedding)
                       ▼                            ▼
            PostgreSQL 17 (db)              monitor-api (lab_monitor)
            pgvector + Apache AGE                   │
            public şeması: uygulama          monitor-worker ──SSH──► lab makineleri
            monitor şeması: izleme           monitor-prometheus (GPU geçmişi)
```

| Servis | Görev | Dışarı açık mı |
|---|---|---|
| `frontend` | React uygulamasını sunar, `/api` isteklerini backend'e geçirir | Sadece `127.0.0.1:4400` |
| `backend` | Hesaplar, makaleler, arama, soru-cevap, grafik, izleme köprüsü | Hayır (frontend üzerinden) |
| `db` | Tüm kalıcı veri; vektörler (pgvector) ve grafik (AGE) dahil | Sadece `127.0.0.1:15432` |
| `monitor-*` | Makine izleme (ADR-0004) | Hayır |
| `ollama` | İsteğe bağlı; çoğu kurulumda Ollama sunucuda doğrudan çalışır | Hayır |

## Backend katmanları (ADR-0001)

```
app/
  domain/        saf kurallar ve tipler: parçalama, RRF, sıralama, şifre özeti, grafik puanı
  application/   kullanım durumları: LibraryService, SearchService, AskService, GraphService, AccountService, GroupService
  ports/         dış dünyanın arayüzleri (Protocol): PaperRepository, GraphRepository, Embedder, ChatModel, ...
  adapters/
    inbound/http/   FastAPI yönlendiricileri, giriş/çıkış modelleri, oturum bağımlılığı
    outbound/       Postgres, AGE, Ollama, pypdf, arXiv, izleme servisi
  main.py        yapılandırma: adaptörleri seçer, servisleri bağlar
```

- **Bağımlılık yönü:** `adapters → application → ports/domain`. `domain` hiçbir çerçeveyi bilmez.
- **Denetim:** `test_architecture.py` import'ları ve dosya boyunu her test koşusunda kontrol eder.
- **Postgres adaptörü:** tek `PostgresRepository` sınıfı. İçinde dört karışım (mixin) var: `PapersMixin`, `GroupsMixin`, `AccountsMixin`, `GraphMixin`. Her biri kendi dosyasında.
- **Testlerde** gerçek Postgres kullanılır. Model ve arXiv yerine sahteleri (`tests/conftest.py`) konur.

## Bir isteğin yolu

1. Tarayıcı `vla_session` çerezini gönderir. `same_site_only` ara katmanı, başka siteden gelen yazma isteklerini reddeder.
2. `who` bağımlılığı çerezin özetini `sessions` tablosunda arar ve bir `Session` üretir. Bu adım sistem bağlantısıyla yapılır.
3. Servis, depoyu kullanıcının kimliğiyle (`uid`) çağırır.
4. Depo her sorguyu `_as(uid)` içinde çalıştırır. Bu, işlem boyunca rolü `vla_app` yapar ve `app.user_id`'yi ayarlar. Row-level security (RLS) bu değere bakarak satırları süzer (ADR-0006).
5. Kişiye bağlı olmayan işler `_system()` ile yapılır: giriş, oturum, migration, grafik bakımı.

## Veri modeli

Migration'lar `backend/migrations/` altında, sırayla ve bir kez uygulanır (`schema_migrations`).

| Migration | Ekledikleri |
|---|---|
| `001_papers_notes` | `papers`, `chunks` (metin parçası, embedding, `tsvector`), `notes` |
| `002_accounts_groups` | `users`, `sessions`, `invites`, `groups`, `group_members`, `paper_groups`; makaleye sahip ve görünürlük; nota yazar ve görünürlük; `vla_app` rolü, yardımcı fonksiyonlar, RLS politikaları |
| `003_graph` | AGE eklentisi, `lab_graph` grafiği, `papers.embedding` (makalenin ortalama vektörü) |

- **Görünürlük:**
  - Makale: `lab` (herkes), `groups` (seçilen grupların üyeleri), `private` (sahibi).
  - Not: `shared` (makaleyi gören herkes), `private` (yazarı).
- **Grup akışı:** `paper_groups` ve ortak notlar üzerinden bir UNION sorgusuyla hesaplanır. Ayrı bir akış tablosu yok.
- **İzleme** kendi `monitor` şemasında, kendi rolleriyle çalışır. Uygulama tablolarına dokunmaz.

## Makale ekleme

1. PDF yüklenir ya da arXiv'den indirilir. `pypdf` sayfa sayfa metni çıkarır.
2. **Parçalama** (`domain/library.py`): sayfa başına 1200 karakterlik parçalar, 200 karakter örtüşme. Her parça sayfa numarasını taşır.
3. Parçalar `qwen3-embedding` ile vektöre çevrilir. Model kapalıysa makale yine eklenir; vektörler sonra `POST /api/reindex` ile doldurulur.
4. **Grafik güncellemesi:** makalenin ortalama vektörü hesaplanır, en yakın 5 makaleye `SIMILAR` bağı kurulur, yazarlara `WROTE` bağı eklenir (ADR-0007). Grafik hatası makale eklemeyi bozmaz; günlüğe yazılır.

## Arama ve soru-cevap

- **Karma arama** (`SearchService`, ADR-0002):
  - Postgres tam metin araması (`simple` sözlük) ve pgvector kosinüs araması, her biri 50 aday.
  - İki sıralama reciprocal rank fusion (`k=60`) ile birleşir. Puanları ayarlamaya gerek kalmaz.
- **Soru-cevap** (`AskService`):
  1. Karma aramadan en iyi 6 kaynak alınır.
  2. **Grafik genişletmesi** (`GRAPH_IN_ASK`, varsayılan açık, ADR-0008): ilk 3 kaynağın makalelerinden grafikte bağlı makaleler bulunur. Bunlardan en fazla 3'ünün soruya en uygun parçası kaynaklara eklenir.
  3. Kaynaklar numaralı bağlam olarak yerel sohbet modeline verilir. Model her iddiayı `[n]` ile kaynağa bağlar.
  4. Kaynak yoksa `no_sources`, model kapalıysa `model_unavailable` döner. Kaynaklar yine gösterilir.

## Grafik (ADR-0007)

- **Yer:** Apache AGE, aynı Postgres'te `lab_graph`.
- **Düğümler:** `Paper {pid}`, `Author {key}`. `key`, yazar adının küçük harfe çevrilip boşlukları düzeltilmiş halinin sha256 özetinin ilk 32 karakteri.
- **Bağlar:** `(:Author)-[:WROTE]->(:Paper)` ve `(:Paper)-[:SIMILAR {w}]->(:Paper)`.
- **İlgili makale puanı** (`domain/graph.py`):
  - Ortak yazar: 2 + yazar sayısı.
  - Doğrudan benzerlik: `w`.
  - Bir benzer makale üzerinden: `0.5 × w1 × w2`.
  - Her makale için en iyi neden tutulur, en fazla 8 sonuç döner.
- **Okuma kuralı:** sorgu, sadece kişinin görebildiği kimlikler arasında dolaşır. Ara düğüm de bu listede olmalı. Sonuçların başlıkları RLS altında okunur.

## İzleme köprüsü (ADR-0004)

- `/api/monitor/*` istekleri `monitor-api`'ye geçirilir. Sadece belli yollar ve sorgu değerleri geçer.
- Backend her isteğe Ed25519 ile imzalı, 60 saniyelik bir kimlik ekler. İçinde şunlar var: `sub` = hesap uuid, `role` = admin/member, `auth_time` = şifrenin son girildiği an.
- Hassas işlemler (makine ekleme) son 5 dakikada girilmiş bir şifre ister. Gerekirse arayüz şifreyi yeniden sorar (`POST /api/auth/confirm`).

## Frontend

- React 19, Vite, Tailwind, shadcn/ui, TanStack Query.
- **Tipler** `shared/openapi.json`'dan üretilir (`npm run gen:api`). Elle tip yazılmaz (ADR-0009). Backend değişince `python backend/scripts/export_openapi.py` ve `npm run gen:api` çalıştırılır; mimari testi eski şemayı yakalar.
- **Özellik klasörleri:** `features/library`, `ask`, `groups`, `machines`, `auth`.
- **Oturum:** `SessionGate` oturumu yoksa giriş ekranını gösterir. 401 cevabı `vla:signed-out`, yeniden şifre gereken 403 ise `vla:reauth` olayını tetikler.

## Bilerek basit tutulanlar

- **Kuyruk yok.** Makale ekleme ve embedding istek içinde yapılır. Bir lab için yeterli; büyük PDF'lerde istek uzun sürer.
- **Önbellek yok.** Postgres sorguları bu ölçekte milisaniyeler sürer.
- **Tek süreç.** Yatay ölçek gerekmez.
