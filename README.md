# İTÜ Vision Lab Assistant

İTÜ Vision Lab için sade bir araştırma asistanı. Dört iş yapar:

- **Makale ekleme:** PDF yükle ya da arXiv kimliği yaz.
- **Not ekleme:** makaleye, isteğe bağlı sayfa numarasıyla.
- **RAG:** kütüphaneye soru sor. Yerel model cevap verir, kaynakları [1] diye gösterir.
- **Monitoring:** lab makinelerinin GPU, bellek, disk ve süreçleri; boş GPU bulma, uyarılar, geçmiş grafikleri.

Modeller yerelde çalışır (Ollama). Makale ve not verisi dışarı gitmez. arXiv'den ekleme dışında internet gerekmez.

## Çalıştırma

```powershell
copy backend\.env.example backend\.env        # şifreleri değiştir
python monitor\make_env.py --ranges 160.75.0.0/16 --source <bu sunucunun adresi>   # bir kez
ollama pull qwen3:8b
ollama pull qwen3-embedding:0.6b
docker compose up -d --build
```

Tarayıcıda http://127.0.0.1:4400 adresini aç. İlk açılan hesap yönetici olur. Diğer üyeler, yöneticinin hesap menüsünden oluşturduğu davet koduyla kayıt olur.

## Hesaplar, gruplar, paylaşım

- **Giriş:** kullanıcı adı ve şifre. Şifre scrypt ile saklanır. Oturum HttpOnly, SameSite=Lax bir çerezde tutulur. Başka siteden gelen yazma istekleri reddedilir. Aynı kullanıcı adına 15 dakikada 10 yanlış şifre girilirse o ad kilitlenir.
- **Davet:** her kod tek kullanımlıktır ve 7 gün geçerlidir. Veritabanında sadece özeti tutulur.
- **Makale kimin:** makaleyi ekleyen sahibidir. Sahibi "Tüm lab", "Seçtiğim gruplar" ya da "Yalnızca ben" seçer. Makaleyi bir gruba göndermek onu o grubun akışına da koyar.
- **Notlar:** ortak (makaleyi gören herkes görür) ya da yalnızca yazana açık.
- **Gruplar:** her üye grup kurabilir. Kuran kişi sahibidir, üye ekler ve çıkarır. Üyeler gruptan çıkabilir. Grup sayfasında üyeler, gruptaki makaleler ve son hareketler (paylaşılan makaleler, ortak notlar) görünür.
- **Arama ve sorular** sadece kişinin görebildiği makale ve notlarda çalışır.
- **Nasıl zorlanıyor:** Postgres row-level security (`backend/migrations/002_accounts_groups.sql`). Backend her isteği `vla_app` rolüyle ve kişinin kimliğiyle çalıştırır, yani sorguda bir filtre unutulsa bile veritabanı görünmeyeni döndürmez. Şifre, oturum ve davet tablolarını bu rol hiç okuyamaz. `backend/tests/test_sharing.py` her gizli şeyi her okuma yolundan arar.
- **Accounts öncesi veriler:** sahibi olmayan eski makale ve notlar ilk açılan hesaba geçer. İlk hesap, eski "yerel yönetici"nin monitoring kimliğini alır; önceden eklenen makineler görünmeye devam eder.
- **Https:** uygulama https arkasında sunulursa backend'e `SECURE_COOKIE=true` verin.

## Yapı

| Klasör | Ne |
|---|---|
| `backend/` | FastAPI, hexagonal: `domain`, `application`, `ports`, `adapters`. PostgreSQL + pgvector. |
| `frontend/` | React, Vite, shadcn. Tipler `shared/openapi.json`'dan üretilir. |
| `monitor/` | Eski platformun izleme servisi (`lab_monitor`), değiştirilmeden alındı. |
| `shared/` | Backend'in API şeması ve ondan üretilen TypeScript tipleri. |

## Makale grafiği (Apache AGE)

- Grafik aynı Postgres'te, Apache AGE eklentisiyle duruyor (`db/Dockerfile`, `backend/migrations/003_graph.sql`). Ayrı bir graf veritabanı yok.
- **Düğümler:** makaleler ve yazarlar. Yazar adı değil, adın özeti saklanır.
- **Bağlar:** `WROTE` (yazar → makale) ve `SIMILAR` (her makaleden embedding'i en yakın 5 makaleye; makalenin vektörü parçalarının ortalaması).
- **Kullanım:** makale sayfasındaki "İlgili makaleler": ortak yazar, doğrudan benzerlik ya da bir benzer makale üzerinden 2 adım.
- **Gizlilik:** AGE tabloları RLS dışında. Grafikte metin yok; her Cypher sorgusu sadece kişinin görebildiği makaleler arasında dolaşır (liste RLS altında çıkarılır) ve sonuçlar yine RLS altında okunur. `backend/tests/test_graph.py` gizli makalenin hem sonuç hem ara adım olarak çıkmadığını dener.
- Grafik makale eklenince ve silinince güncellenir. Toptan yeniden kurmak için (yönetici): `POST /api/graph/rebuild`.
- AGE paketi PostgreSQL'in apt deposundan gelir; Postgres 17 için şu an 1.7.0 aday sürümü (`1.7.0~rc0`).

## Monitoring

`monitor/` eski platformdaki servisin aynısıdır. Ayrı çalışır ve veritabanında kendi `monitor` şemasıyla kendi rollerini kullanır.

- **Kurulum:** `python monitor/make_env.py --ranges <CIDR>` iki dosya yazar. Bu dosyalar git'e girmez.
  - `monitor/monitor.env`: veritabanı şifreleri, anahtar şifreleme anahtarı, izinli ağlar.
  - `monitor/identity.env`: backend'in kimlik imzalama anahtarı.
- **Makine ekleme:** Makineler sayfası → **Makine ekle**. Servis makineye özel bir SSH anahtarı üretir ve bir satır verir. Bu satırı makinedeki `~/.ssh/authorized_keys` dosyasına eklersin. Anahtar sadece salt-okunur ölçüm betiğini çalıştırabilir. İstersen satırı bir kez şifreyle de ekletebilirsin; şifre saklanmaz.
- **Ölçüm:** 15 saniyede bir yapılır. Geçmiş Prometheus'ta 90 gün tutulur.
- **İzinli ağlar:** sadece `--ranges` içindeki adreslere bağlanılır. Değiştirmek için `monitor.env` içindeki `MONITOR_ALLOWED_RANGES` değerini düzenle.
- **Kimlik:** backend her isteği giriş yapan kişi adına imzalar (`backend/app/adapters/outbound/monitor_service.py`): hesabın uuid'si, yönetici ya da üye, ve şifrenin en son ne zaman girildiği. Makine eklemek son 5 dakikada girilmiş bir şifre ister; arayüz gerekirse şifreyi tekrar sorar.
- **Alınmayanlar:** eski platformdaki komut çalıştırma (`lab_exec`), masaüstü programı ve ajan MCP aracı alınmadı. Migration'lar eski şemanın tamamını kurar; o tablolar boş kalır.

## Testler

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -q
```

- Veritabanı testleri `TEST_DATABASE_URL` ister. Yoksa atlanır. Test veritabanında AGE olmalı: `docker build -t vla-db:age db` ile kurulan imajı kullanın.
- `monitor/tests` eski platformdaki testlerdir. Çoğu Postgres (`TEST_DB_HOST`, varsayılan `127.0.0.1:55432`) ister; `test_collect` ise Docker ister.

## Bilerek olmayanlar

- **Bildirim yok.** Gruba makale atılınca e-posta vb. gitmez; akış sadece grup sayfasında.
- **Şifre sıfırlama yok.** Şifresini unutan için şimdilik veritabanından elle sıfırlamak gerekir.
- **GraphRAG yok.** Grafik şimdilik sadece "İlgili makaleler" için. Sorulara cevap verirken kullanılmıyor; yöntem, veri seti gibi varlıklar da çıkarılmıyor. Sonraki adım bunlar ya da arXiv kataloğunun grafiği.
