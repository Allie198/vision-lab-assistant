# Güvenlik ve gizlilik

Bu belge kimin neyi görebildiğini, bunun nasıl zorlandığını ve nelere karşı **korunmadığını** anlatır. Kararların gerekçeleri ADR-0005, ADR-0006 ve ADR-0007'de.

## Varsayılan tehditler

| Tehdit | Önlem |
|---|---|
| Bir üye, başkasının gizli makalesini ya da notunu görmeye çalışır | Postgres row-level security; her okuma yolunda sızıntı testi |
| Bir kod hatası sorguya filtre koymayı unutur | RLS veritabanında çalışır; uygulama filtresine güvenilmez |
| Başka bir site, kullanıcının tarayıcısından yazma isteği yollar | SameSite=Lax çerez ve `Origin` ≠ `Host` ise yazmanın reddi |
| Şifre tahmini | scrypt özeti; kullanıcı adı başına 15 dakikada 10 yanlış denemede kilit |
| Davet kodu sızar | Tek kullanımlık, 7 gün; veritabanında sadece özeti |
| Çalınan oturum çerezi | HttpOnly (JavaScript okuyamaz); şifre değişince diğer oturumlar kapanır; hassas izleme işlemleri yeni şifre ister |
| İzleme servisine kimlik taklidi | Backend her isteği Ed25519 ile imzalar; token 60 saniye geçerli |
| Grafik üzerinden çıkarım | Grafikte metin yok; sorgular sadece görünür kimlikler arasında dolaşır |

## Kim neyi görür

| Şey | Kimler görür |
|---|---|
| `lab` görünürlüklü makale | Tüm hesaplar |
| `groups` görünürlüklü makale | Sahibi ve seçilen grupların üyeleri |
| `private` makale | Sadece sahibi |
| `shared` not | Notun bağlı olduğu makaleyi görebilen herkes |
| `private` not | Sadece yazarı |
| Grup, üyeleri, akışı | Grubun üyeleri |
| Kişi listesi (kullanıcı adı, görünen ad) | Tüm hesaplar (grup kurmak için gerekli) |
| Şifre özeti, oturumlar, davetler | Hiçbir kullanıcı; uygulama rolü de okuyamaz |
| Makineler | İzleme servisinin kuralları: `pool` makineleri herkes, `personal` makineleri sahibi; `pool` makineyi sadece yönetici ekler |

- **Yönetici** davet üretir, grafiği yeniden kurar, vektörleri yeniden doldurur.
- Yönetici başkasının gizli makalesini **göremez**. RLS'te yöneticiye istisna yok.

## Nasıl zorlanıyor

- **Rol:** backend kişi adına her sorguyu `set local role vla_app` ile çalıştırır. Bu rol sahibi olmadığı tablolarda RLS'i atlayamaz.
- **Kimlik:** `app.user_id` işlem başına `set_config(..., true)` ile ayarlanır. İşlem bitince silinir; havuzdaki bağlantı bir sonraki kişiye taşımaz.
- **Politikalar:** `002_accounts_groups.sql` içinde. Karmaşık kontroller `SECURITY DEFINER` yardımcılarla yapılır: `is_member`, `owns_group`, `owns_paper`, `can_see_paper`. Bu fonksiyonlar `search_path`'i sabitler.
- **Sütun izinleri:** `vla_app`, `users` tablosundan sadece `id, uuid, username, display_name, is_admin` sütunlarını okuyabilir.
- **Yazma:** makale silme ve paylaşım değiştirme sadece sahibine açık. Hem servis hem politika bunu kontrol eder.

## Grafik ve RLS (ADR-0007)

AGE'nin tabloları (`lab_graph` şeması) RLS altında değil ve kişiye göre süzülemez. Bu yüzden şu üç kural var:

1. **Grafikte sadece kimlik var.** Makale için `pid`, yazar için ad özetinin ilk 32 karakteri. Başlık, metin ya da not yok.
2. **Her sorgu görünür kimliklerle sınırlı.** Liste `_as(uid)` altında `select id from papers` ile çıkarılır. Sonuç da, iki adımlı yoldaki ara makale de bu listede olmalı.
3. **Sonuçlar RLS altında okunur.** Başlık ve yazarlar `papers` tablosundan kişinin kimliğiyle okunur.

- **Ad özeti hakkında:** özet tuzsuzdur. Bir yazar adını bilen, grafikte o adın olup olmadığını deneyebilir. Ancak grafiği okumak veritabanı yöneticisi yetkisi ister; uygulama kullanıcıları grafiğe doğrudan erişemez.
- **Cypher'a sadece sayı ve onaltılık anahtar girer.** Kimlikler `int()` ile üretilir, ağırlıklar `round()` ile; anahtarlar `[0-9a-f]{1,64}` kalıbına uymalı. Kullanıcı metni Cypher'a hiç girmez (`postgres_graph.py`).

## Testler

| Dosya | Ne dener |
|---|---|
| `test_sharing.py` | Gizli makale ve not; liste, detay, arama, soru-cevap ve grup akışında; veritabanı seviyesinde doğrudan `_as` ile |
| `test_graph.py` | Gizli makale "İlgili makaleler"de ve soru kaynaklarında çıkmaz; görünmeyen makalenin ilgilileri 404 döner; silinen makale grafikten düşer |
| `test_accounts.py` | Kilit, davet, ilk hesap, şifre değişince oturumların kapanması, başka siteden yazma |
| `test_monitor_bridge.py` | Kimlik imzası, sadece izinli yollar, yeniden şifre isteği |

**Yeni bir okuma yolu ekleyen** (yeni uç, yeni arama, yeni grafik sorgusu), `test_sharing.py` kalıbıyla bir sızıntı testi de ekler: B'nin gizli verisini koy, A'nın onu o yoldan hiç almadığını doğrula.

## Korunmayanlar

- **Veritabanı yöneticisi her şeyi görür.** Postgres süper kullanıcısı RLS'e tabi değildir. Sunucuya erişimi olan, veriye erişir.
- **Disk şifreli değil.** Veritabanı volume'u düz durur. Gerekiyorsa sunucu diskini şifreleyin.
- **Https uygulamanın işi değil.** Uygulama sadece `127.0.0.1:4400`'te dinler. Ağa açmadan önce önüne https sunan bir ters vekil koyun ve `SECURE_COOKIE=true` verin.
- **Şifre sıfırlama, iki adımlı giriş ve e-posta yok.** Sıfırlama elle yapılır (OPERATIONS.md).
- **Model çıktısı doğrulanmaz.** Cevaplar kaynak gösterir ama yanlış olabilir. Arayüz kaynakları her zaman gösterir.
- **Yüklenen PDF'ler** sadece `pypdf` ile metne çevrilir; çalıştırılmaz. Boyut sınırı 50 MB (`MAX_PDF`; nginx 55 MB'a kadar geçirir). Bu sınırın altında da kötü niyetli bir PDF ayrıştırıcıyı bir süre meşgul edebilir.

## Güvenlik açığı bildirmek

Lab içinde yöneticiye doğrudan yazın. Açığı herkese açık bir kanala yazmayın.
