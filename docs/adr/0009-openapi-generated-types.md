# 0009. Frontend tipleri OpenAPI şemasından üretilir

- Durum: Kabul
- Tarih: 2026-12-11

## Bağlam

Backend Python, frontend TypeScript. İki tarafta elle yazılan tipler zamanla ayrışır. Bu ayrışma derlemede değil, çalışma anında ortaya çıkar.

## Karar

- `backend/scripts/export_openapi.py` FastAPI şemasını `shared/openapi.json`'a yazar. Gerçek adaptör gerekmez, sahtelerle çalışır.
- `npm run gen:api` bu şemadan `shared/types/api.ts`'i üretir (`openapi-typescript`).
- Frontend tipleri `api/client.ts` içinde bu dosyadan alır: `S["Paper"]` gibi.
- `test_architecture.py`, kayıtlı şema backend'in ürettiğiyle aynı değilse başarısız olur.

## Gerekçe ve alternatifler

- **Elle tip yazmak:** hızlı ama ayrışır.
- **Tam bir istemci üretmek (orval, openapi-generator):** fazla kod üretir. İstek çağrıları elle ve kısa.

## Sonuçlar

- Bir uç değişince sırası: backend → `export_openapi.py` → `npm run gen:api` → `tsc`. Frontend'deki kırılma derlemede görünür.
- `api.ts` elle düzenlenmez ve 500 satır sınırına tabi değildir.
- Monitor uçları şemaya dahil değildir (`include_in_schema=False`); tipleri `features/machines/lib` içinde elle tutulur.
