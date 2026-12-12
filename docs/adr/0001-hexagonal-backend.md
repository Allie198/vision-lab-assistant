# 0001. Hexagonal backend, kuralları testle denetlenir

- Durum: Kabul
- Tarih: 2026-12-11

## Bağlam

İlk sürüm (`0ac872b`) tek dosyalık bir uygulamaydı. Hesaplar, paylaşım ve grafik eklenecekti. Bunlar test edilmeden eklenirse gizlilik hataları kolayca girer. Projeyi lab öğrencileri sırayla devralacak; yapının kendini anlatması gerekiyor.

## Karar

Backend dört katmana ayrıldı: `domain`, `application`, `ports`, `adapters` (ARCHITECTURE.md). Bağımlılık sadece içe doğru akar. Kurallar `backend/tests/test_architecture.py` ile her test koşusunda denetlenir:

- `domain` uygulamanın başka katmanını ve hiçbir çerçeveyi (FastAPI, psycopg, httpx, numpy) import etmez.
- `application` ve `ports` sadece `domain` ve `ports` kullanır.
- Hiçbir kaynak dosya 500 satırı geçmez. Üretilen `shared/types/api.ts` hariç.
- `shared/openapi.json` backend'in ürettiği şemayla aynı olmalı (ADR-0009).

## Gerekçe ve alternatifler

- **Düz FastAPI + ORM:** başta daha hızlı. Ama veritabanı ayrıntıları servis koduna sızar, sahte modelle test zorlaşır.
- **Hexagonal:** model, PDF okuyucu ve arXiv sahteleriyle hızlı testler; gerçek Postgres ile sızıntı testleri. Ollama ya da veritabanı değişirse sadece bir adaptör değişir.
- **500 satır sınırı:** büyük dosyaları bölmeye zorlar. Postgres adaptörü bu yüzden dört karışıma (mixin) ayrıldı.

## Sonuçlar

- Yeni bir dış bağımlılık önce bir port (Protocol) olarak tanımlanır, sonra adaptörü yazılır, `main.py`'de bağlanır.
- `Adapters` veri sınıfına alan eklenince `scripts/export_openapi.py` içindeki sahte adaptör sayısı da güncellenir.
- Küçük bir özellik birkaç dosyaya dokunur. Bu bilinçli bir bedel.
