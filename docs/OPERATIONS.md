# İşletim

Sunucuyu kuran ve çalıştıran kişi için. Komutlar depo kökünden, PowerShell ile verilmiştir.

## İlk kurulum

```powershell
copy backend\.env.example backend\.env        # POSTGRES_PASSWORD ve DATABASE_URL içindeki şifreyi değiştir
python monitor\make_env.py --ranges 160.75.0.0/16 --source <bu sunucunun adresi>
ollama pull qwen3:8b
ollama pull qwen3-embedding:0.6b
docker compose up -d --build
```

1. http://127.0.0.1:4400 adresini açın. **İlk açılan hesap yönetici olur.** Kurulumu yapan kişi hemen açsın.
2. Yönetici, hesap menüsünden **Davet oluştur** ile her üyeye bir kod verir. Kod tek kullanımlık ve 7 gün geçerli.
3. Lab makinelerini **Makineler → Makine ekle** ile ekleyin (README, Monitoring).

İlk açılışta `db` imajı derlenir. pgvector imajına PostgreSQL apt deposundan Apache AGE eklenir (`db/Dockerfile`). Bu tek seferlik bir indirmedir.

## Ayarlar

`backend/.env` (örnek: `backend/.env.example`):

| Değişken | Varsayılan | Ne işe yarar |
|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `lab`, —, `lab` | `db` konteyneri ilk açılışta bunlarla kurulur |
| `DATABASE_URL` | — | Backend'in bağlandığı adres; Docker içinde host `db` |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Konteynerden sunucudaki Ollama için `http://host.docker.internal:11434` |
| `CHAT_MODEL` | `qwen3:8b` | Cevapları yazan model |
| `EMBED_MODEL` | `qwen3-embedding:0.6b` | Vektör modeli; değiştirirseniz "Embedding modelini değiştirmek" bölümüne bakın |
| `GRAPH_IN_ASK` | `true` | Sorulara grafikten bağlı makalelerin kaynaklarını da ekler (ADR-0008) |
| `SECURE_COOKIE` | `false` | Https arkasında `true` yapın |
| `CORS_ORIGINS` | boş | Sadece frontend başka bir adresten sunuluyorsa |

`monitor/identity.env` dosyası `MONITOR_URL` ve `MONITOR_IDENTITY_KEY` değerlerini taşır. `monitor/monitor.env` izleme servisinin şifrelerini taşır. İkisini de `make_env.py` yazar; ikisi de git'e girmez.

## Güncelleme

```powershell
git pull
docker compose up -d --build
```

- Backend açılırken yeni migration'ları sırayla ve bir kez uygular. Aynı anda iki backend açılırsa kilit sayesinde biri bekler.
- **Veri volume'ları silinmez.** `docker compose down -v` **kullanmayın**; bu bütün veriyi siler.
- Yeni bir sürüm `monitor.env`'e değer eklemek isterse: `python monitor\make_env.py --add-missing`.

## Yedek ve geri yükleme

Bütün kalıcı veri `pgdata` volume'unda. GPU geçmişi `monitor_history`'de; o kaybolursa sadece grafikler boşalır.

```powershell
# yedek (veritabanı çalışırken alınabilir)
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > yedek.dump

# geri yükleme: boş bir kurulumda, backend kapalıyken
docker compose stop backend monitor-api monitor-worker
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < yedek.dump
docker compose start backend monitor-api monitor-worker
```

- Yedekte AGE grafiği de vardır. Geri yüklemeden sonra emin olmak için grafiği yeniden kurun (aşağıda).
- `monitor/monitor.env` ve `monitor/identity.env` dosyalarını da yedekleyin. Bunlar olmadan kayıtlı SSH anahtarları çözülemez.
- Yedekler kişilerin gizli makalelerini de içerir. Yedek dosyasını sunucu kadar koruyun.

## Sık işler

### Grafiği yeniden kurmak

Grafik makale eklenince ve silinince kendiliğinden güncellenir. Bir hata yüzünden eksik kaldıysa ya da geri yüklemeden sonra, yönetici hesabıyla:

```
POST /api/graph/rebuild
```

Bu, her makalenin ortalama vektörünü ve bağlarını baştan hesaplar. Birkaç bin makalede birkaç dakika sürer.

### Model kapalıyken eklenen makaleler

Ollama kapalıyken eklenen makaleler kelime aramasında çıkar, anlam aramasında çıkmaz. Ollama açılınca yönetici şunu çağırır:

```
POST /api/reindex
```

Bu, eksik vektörleri doldurur. En az bir vektör doldurulduysa grafiği de tazeler.

### Embedding modelini değiştirmek

Farklı boyutlu vektörler birbiriyle karşılaştırılmaz. Sorgular sadece aynı boyuttaki vektörlere bakar.

1. `EMBED_MODEL`'i değiştirin ve backend'i yeniden başlatın.
2. Eski vektörleri silin: `update chunks set embedding = null; update notes set embedding = null; update papers set embedding = null;`
3. Yönetici olarak `POST /api/reindex` çağırın.

### Şifresini unutan üye

Uygulamada şifre sıfırlama yok (ADR-0005). Yönetici, sunucuda:

```powershell
docker compose exec backend python -c "from app.domain.accounts import hash_password; print(hash_password('gecici-sifre-123'))"
```

Çıkan özeti `users` tablosuna yazın ve kişinin oturumlarını kapatın:

```sql
update users set password_hash = '<özet>' where username = '<kullanıcı adı>';
delete from sessions where user_id = (select id from users where username = '<kullanıcı adı>');
```

Kişiye geçici şifreyi güvenli bir kanaldan iletin. Kişi girişten sonra hesap menüsünden değiştirsin.

### Bir hesabı kapatmak

```sql
delete from users where username = '<kullanıcı adı>';
```

- Kişinin oturumları, üyelikleri ve kurduğu gruplar silinir.
- Makaleleri ve notları silinmez, sahipsiz kalır. `lab` makaleleri herkese görünmeye devam eder. Kişinin gizli makaleleri ve gizli notları ise artık kimseye görünmez, ama veritabanında durur.
- Sahipsiz bir makaleyi başkasına vermek için: `update papers set owner_id = (select id from users where username = '<yeni sahip>') where owner_id is null;`
- Kalıcı silme olduğu için önce yedek alın.

### Ağa açmak

Uygulama sadece bu bilgisayarda (`127.0.0.1:4400`) dinler. Lab ağına açmak için:

1. Önüne https sunan bir ters vekil koyun (Caddy, nginx). Vekil `/api` dahil her şeyi `127.0.0.1:4400`'e geçirsin ve `Host` başlığını korusun.
2. Backend'e `SECURE_COOKIE=true` verin.
3. `docker-compose.yml`'deki port bağını değiştirmeyin; vekil aynı makinede dursun.

## Sorun giderme

| Belirti | Bakılacak yer |
|---|---|
| Cevap yerine "Dil modeline şu an ulaşılamıyor" | `ollama list`; `OLLAMA_URL`; model ilk çağrıda belleğe yüklenirken birkaç saniye sürebilir |
| Arama sadece kelimeyle çalışıyor | Embedding modeli kapalıydı; `POST /api/reindex` |
| "İlgili makaleler" boş | Tek makale varken normaldir; değilse `POST /api/graph/rebuild` ve `docker compose logs backend` içinde `graph:` satırları |
| Yazma istekleri 403 dönüyor | Vekil `Host` başlığını değiştiriyor ya da sayfa başka bir adresten açılmış |
| Makineler sayfası kapalı | `monitor/identity.env` yok ya da `MONITOR_URL` boş |
| Backend açılmıyor, migration hatası | `docker compose logs backend`; `db` imajı AGE'siz eski imaj olabilir: `docker compose build db` |

## Testler

```powershell
docker build -t vla-db:age db
docker run -d --rm --name vla-testdb -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test -p 127.0.0.1:15499:5432 vla-db:age
$env:TEST_DATABASE_URL = "postgresql://test:test@127.0.0.1:15499/test"
cd backend; ..\.venv\Scripts\python -m pytest -q
docker stop vla-testdb
```

- Veritabanı testleri `TEST_DATABASE_URL` yoksa atlanır.
- Testler bu veritabanını her testte boşaltır. **Gerçek veritabanına bağlamayın.**
- Frontend: `cd frontend; npx tsc -b; npx eslint src; npx vite build`.
