# 0003. Modeller yerelde, Ollama üzerinden

- Durum: Kabul
- Tarih: 2026-12-10

## Bağlam

Kütüphanede yayımlanmamış taslaklar ve hakem değerlendirmesindeki makaleler olabilir. Bunların bir bulut API'sine gönderilmesi istenmiyor. Lab'de GPU'lu makineler var.

## Karar

- Sohbet ve embedding modelleri Ollama ile yerelde çalışır. Varsayılanlar `qwen3:8b` ve `qwen3-embedding:0.6b`.
- Uygulama ikisine de port (`ChatModel`, `Embedder`) üzerinden ulaşır; adaptör `adapters/outbound/ollama.py`.
- Sohbet modeli `think: false` ile çağrılır. Embedding vektörleri birim uzunluğa normalize edilir.
- **Model kapalıyken uygulama durmaz:**
  - Makale yine eklenir, vektörsüz kalır.
  - Arama kelime aramasıyla devam eder.
  - Soru-cevap kaynakları gösterir ve `model_unavailable` döner.

## Gerekçe ve alternatifler

- **Bulut API'si:** daha güçlü cevaplar, ama veri dışarı çıkar ve maliyet doğar.
- **vLLM / llama.cpp sunucusu:** daha hızlı olabilir. Ollama ise kurulumu en kolay olan ve model değiştirmesi tek komut olan seçenek. Port sayesinde ileride değiştirilebilir.
- **8B model:** tek bir 12 GB GPU'ya sığar. Kaynakları gösterip alıntı yapmak için yeterli. Daha büyük bir model `CHAT_MODEL` ile seçilebilir.

## Sonuçlar

- İnternet sadece arXiv'den makale eklerken gerekir.
- Model ilk çağrıda belleğe yüklenir; bu birkaç saniye sürer.
- Embedding modelini değiştirmek bütün vektörlerin yeniden hesaplanmasını gerektirir (OPERATIONS.md).
