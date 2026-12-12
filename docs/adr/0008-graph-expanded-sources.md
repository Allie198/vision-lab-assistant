# 0008. Sorulara grafikten bağlı makalelerin kaynakları eklenir

- Durum: Kabul
- Tarih: 2026-12-12

## Bağlam

Düz RAG sadece soruya benzeyen parçaları bulur. "ViT ne kadar ön eğitim verisi ister" gibi bir soruda cevap, aynı yazarların ya da benzer bir makalenin parçasında olabilir ve soruyla kelime paylaşmayabilir. Grafik (ADR-0007) bu bağları zaten tutuyor.

## Karar

GraphRAG'in ilk adımı olarak `AskService` şöyle çalışır:

1. Karma aramadan en iyi 6 kaynak alınır (ADR-0002).
2. İlk 3 kaynağın makalelerinden (`GRAPH_SEEDS`) grafikte bağlı makaleler bulunur. Kural ve puanlar "İlgili makaleler" ile aynı.
3. Zaten kaynaklar arasında olmayan en iyi 3 makale (`GRAPH_EXTRA`) seçilir. Her birinin soruya en uygun parçası eklenir: önce vektörle, vektör yoksa kelimeyle, o da yoksa ilk parça.
4. Bu kaynaklar `via: "graph"` ve bağ nedeniyle (`why`: `author`, `similar`, `neighbour`) işaretlenir. Modele "a related paper" notuyla verilir. Arayüz "İlgili makale olarak eklendi: ..." diye gösterir.
5. Grafik hatası cevabı bozmaz; sadece ek kaynak gelmez.
6. `GRAPH_IN_ASK=false` ile kapatılır. Karşılaştırma için kullanılabilir.

## Gerekçe ve alternatifler

- **Varlık çıkarımı (yöntem, veri seti, görev):** daha zengin bağlar sağlar, ama her makale için model çağrısı ister ve yavaştır. Sonraki adım.
- **Topluluk özetleri (Microsoft GraphRAG):** genel sorular için güçlü. Ama bir özet gizli bir makaleyi içerirse, onu göremeyen kişiye gösterilemez. Kişiye göre özet üretmek pahalı. Şimdilik yapılmadı.
- **Ek kaynakları modele vermeden sadece göstermek:** cevaba katkı sağlamaz.

## Sonuçlar

- Bağlam en fazla 9 kaynağa çıkar. 8B model için bu sınır içinde.
- Ek kaynaklar kişinin görebildiği makalelerden gelir. Kimlik listesi ve parçalar RLS altında okunur. Test: `test_graph.py::test_ask_adds_sources_from_linked_papers`.
- Etkisi henüz bir soru setiyle ölçülmedi. Açık bırakılıp bırakılmayacağına ölçümle karar verilmeli: aynı soru seti, `GRAPH_IN_ASK` açık ve kapalı, cevapta doğru kaynağın bulunma oranı.
