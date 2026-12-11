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

Tarayıcıda http://127.0.0.1:4400 adresini aç.

## Yapı

| Klasör | Ne |
|---|---|
| `backend/` | FastAPI, hexagonal: `domain`, `application`, `ports`, `adapters`. PostgreSQL + pgvector. |
| `frontend/` | React, Vite, shadcn. Tipler `shared/openapi.json`'dan üretilir. |
| `monitor/` | Eski platformun izleme servisi (`lab_monitor`), değiştirilmeden alındı. |
| `shared/` | Backend'in API şeması ve ondan üretilen TypeScript tipleri. |

## Monitoring

`monitor/` eski platformdaki servisin aynısıdır. Ayrı çalışır ve veritabanında kendi `monitor` şemasıyla kendi rollerini kullanır.

- **Kurulum:** `python monitor/make_env.py --ranges <CIDR>` iki dosya yazar. Bu dosyalar git'e girmez.
  - `monitor/monitor.env`: veritabanı şifreleri, anahtar şifreleme anahtarı, izinli ağlar.
  - `monitor/identity.env`: backend'in kimlik imzalama anahtarı.
- **Makine ekleme:** Makineler sayfası → **Makine ekle**. Servis makineye özel bir SSH anahtarı üretir ve bir satır verir. Bu satırı makinedeki `~/.ssh/authorized_keys` dosyasına eklersin. Anahtar sadece salt-okunur ölçüm betiğini çalıştırabilir. İstersen satırı bir kez şifreyle de ekletebilirsin; şifre saklanmaz.
- **Ölçüm:** 15 saniyede bir yapılır. Geçmiş Prometheus'ta 90 gün tutulur.
- **İzinli ağlar:** sadece `--ranges` içindeki adreslere bağlanılır. Değiştirmek için `monitor.env` içindeki `MONITOR_ALLOWED_RANGES` değerini düzenle.
- **Kimlik:** henüz giriş sistemi yok. Backend her isteği tek bir yerel yönetici adına imzalar (`backend/app/adapters/outbound/monitor_service.py`). Uygulama bu yüzden sadece 127.0.0.1'de açılır.
- **Alınmayanlar:** eski platformdaki komut çalıştırma (`lab_exec`), masaüstü programı ve ajan MCP aracı alınmadı. Migration'lar eski şemanın tamamını kurar; o tablolar boş kalır.

## Testler

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -q
```

- Veritabanı testleri `TEST_DATABASE_URL` ister. Yoksa atlanır.
- `monitor/tests` eski platformdaki testlerdir. Çoğu Postgres (`TEST_DB_HOST`, varsayılan `127.0.0.1:55432`) ister; `test_collect` ise Docker ister.

## Bilerek olmayanlar

- **Giriş ve kullanıcı yok.** Ekibe açmadan önce eklenmeli. Eklenince monitoring'deki yerel yönetici gerçek kullanıcıyla değişir.
- **Özel / ortak not ayrımı yok.**
- **GraphRAG yok.** Sonraki aşama: arXiv'den CS makalelerini çekip graf kurmak. Önce web'de makale taramayla karşılaştırılıp faydası ölçülmeli. Graf büyürse Neo4j gibi ayrı bir veritabanı düşünülebilir.
