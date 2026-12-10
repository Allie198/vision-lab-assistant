# İTÜ Vision Lab Assistant

İTÜ Vision Lab için sade bir araştırma asistanı. Dört iş yapar:

- **Makale ekleme:** PDF yükle ya da arXiv kimliği yaz.
- **Not ekleme:** makaleye, isteğe bağlı sayfa numarasıyla.
- **RAG:** kütüphaneye soru sor. Yerel model cevap verir, kaynakları [1] diye gösterir.
- **Monitoring:** makinelerin GPU, bellek ve disk durumu; boş GPU listesi.

Modeller yerelde çalışır (Ollama). Hiçbir veri dışarı gitmez. arXiv'den ekleme dışında internet gerekmez.

## Çalıştırma

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
ollama pull qwen3:8b
ollama pull qwen3-embedding:0.6b
.venv\Scripts\python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 4400
```

Tarayıcıda http://127.0.0.1:4400 adresini aç.

Test: `.venv\Scripts\python -m pytest -q` (Ollama gerekmez, sahte model kullanılır).

## Ayarlar

| Değişken | Varsayılan |
|---|---|
| `LITE_DATA_DIR` | `.data` |
| `LITE_OLLAMA_URL` | `http://127.0.0.1:11434` |
| `LITE_CHAT_MODEL` | `qwen3:8b` |
| `LITE_EMBED_MODEL` | `qwen3-embedding:0.6b` |
| `LITE_MACHINES` | `machines.toml` |
| `LITE_MONITOR_INTERVAL` | `30` saniye |

Uzak makineler için `machines.example.toml` dosyasını `machines.toml` olarak kopyala.

## Nasıl çalışır

- **Veri:** tek SQLite dosyası (`.data/lite.sqlite`). Şema numaralı migration'larla kurulur (`app/db.py`), her biri bir kez çalışır.
- **Arama:** FTS5 kelime araması ve embedding benzerliği, RRF ile birleşir. Notlar da aranır.
- **Model kapalıysa:** makale yine eklenir, kelime araması çalışır. Model açılınca `POST /api/reindex` eksik embedding'leri doldurur. Sohbet modeli kapalıysa soru ekranı sadece kaynakları gösterir.
- **Monitoring:** her makineye SSH ile sabit, salt-okunur bir komut gider. Komut config'ten değil koddan gelir. 2 dakikadır cevap vermeyen makine "cevap vermiyor" olur. Boş GPU: kullanım %5 altı ve bellek 1 GB altı.

## Bilerek olmayanlar

- **Giriş ve kullanıcı yok.** Sadece 127.0.0.1'de dinler. Ekip kullanımına açmadan önce giriş eklenmeli.
- **Özel / ortak not ayrımı yok.**
- **GraphRAG yok.** Sonraki aşama: arXiv'den CS makalelerini çekip graf kurmak. Graf büyürse Neo4j gibi ayrı bir veritabanı düşünülebilir. Önce web'de makale taramayla karşılaştırılıp faydası ölçülmeli.
- Vektör araması her sorguda bütün parçaları tarar. Birkaç bin makaleye kadar yeterli.
