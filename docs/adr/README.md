# Karar kayıtları (ADR)

Her önemli karar bir dosya. Karar değişirse eski dosya silinmez; durumu güncellenir ve yeni bir ADR yazılır.

| No | Karar | Durum |
|---|---|---|
| [0001](0001-hexagonal-backend.md) | Hexagonal backend, kuralları testle denetlenir | Kabul |
| [0002](0002-postgres-pgvector-hybrid-search.md) | Tek veritabanı: PostgreSQL + pgvector; karma arama ve RRF | Kabul |
| [0003](0003-local-models-ollama.md) | Modeller yerelde, Ollama üzerinden | Kabul |
| [0004](0004-monitoring-reused-signed-identity.md) | İzleme servisi değiştirilmeden alındı; kimlik imzalı token ile | Kabul |
| [0005](0005-accounts-invites-sessions.md) | Davetle kayıt, şifre + çerez oturumu, ilk hesap yönetici | Kabul |
| [0006](0006-sharing-row-level-security.md) | Paylaşım Postgres row-level security ile zorlanır | Kabul |
| [0007](0007-apache-age-paper-graph.md) | Makale grafiği Apache AGE ile aynı Postgres'te | Kabul |
| [0008](0008-graph-expanded-sources.md) | Sorulara grafikten bağlı makalelerin kaynakları eklenir | Kabul |
| [0009](0009-openapi-generated-types.md) | Frontend tipleri OpenAPI şemasından üretilir | Kabul |
| [0010](0010-what-we-left-out.md) | Bilerek yapılmayanlar | Kabul |

## Şablon

```markdown
# 00NN. Kısa başlık

- Durum: Önerildi | Kabul | Yerine geçti: ADR-00NN
- Tarih: YYYY-AA-GG

## Bağlam
Hangi sorun, hangi kısıtlar.

## Karar
Ne seçildi, tek paragrafta.

## Gerekçe ve alternatifler
Neler düşünüldü, neden elendi.

## Sonuçlar
Kazanılan, kaybedilen, artık uyulması gereken kurallar, nasıl denetlendiği.
```
