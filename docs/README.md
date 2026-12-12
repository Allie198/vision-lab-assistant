# Dokümanlar

| Belge | Ne anlatır | Kimin için |
|---|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Parçalar, katmanlar, bir isteğin yolu, veri modeli | Kodu değiştirecek herkes |
| [SECURITY.md](SECURITY.md) | Kim neyi görür, nasıl zorlanır, neye karşı korunmuyor | Kodu değiştiren, sunucuyu açan |
| [OPERATIONS.md](OPERATIONS.md) | Kurulum, ayarlar, yedek, güncelleme, sık işler | Sunucuyu çalıştıran |
| [adr/](adr/README.md) | Verilmiş kararlar ve gerekçeleri | Bir kararı değiştirmeden önce okuyan |

Kullanıcıya yönelik özet ve hızlı başlangıç kök dizindeki [README.md](../README.md) dosyasında.

## Bu belgeleri güncel tutmak

- **Kalıcı bir karar** (yeni bağımlılık, veri modeli, güvenlik kuralı, bir yolu bilerek seçmemek) yeni bir ADR ister. Şablon: [adr/README.md](adr/README.md).
- **Eski bir kararı değiştirmek:** eski ADR silinmez. Durumu "Yerine geçti: ADR-00NN" yapılır, yeni ADR yazılır.
- **Davranış değişirse** ARCHITECTURE, SECURITY ve OPERATIONS'taki ilgili satır aynı commit'te güncellenir.
- **Kod kuralları** `backend/tests/test_architecture.py` ile denetlenir. Belge ile test çelişirse test doğrudur; belge düzeltilir.
- Her kaynak dosya, bu belgeler dahil, en fazla 500 satır olabilir (ADR-0001).
