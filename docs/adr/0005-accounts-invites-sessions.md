# 0005. Davetle kayıt, şifre + çerez oturumu, ilk hesap yönetici

- Durum: Kabul
- Tarih: 2026-12-12

## Bağlam

Lab üyeleri gruplar kurup makale paylaşacak. Bunun için kim olduğunu bilmek gerekiyor. Uygulama tek sunucuda, internete kapalı başlıyor; e-posta sunucusu yok. İTÜ'nün tek oturum açma sistemine bağlanmak için ayrıca izin gerekiyor.

## Karar

- **Kayıt:** sadece davetle. Yönetici tek kullanımlık, 7 gün geçerli bir kod üretir. Veritabanında kodun sha256 özeti tutulur.
- **İlk hesap:** davetsiz açılır ve yönetici olur. Aynı anda iki kişi denerse advisory lock biri dışında hepsini davete düşürür.
- **Şifre:**
  - En az 10 karakter.
  - scrypt (`n=2^14`) ile özetlenir.
  - Var olmayan kullanıcı adında da sahte bir özet hesaplanır; yanıt süresi adın var olup olmadığını ele vermez.
- **Kilit:** bir kullanıcı adına 15 dakikada 10 yanlış şifre girilirse, pencere bitene kadar giriş kapanır.
- **Oturum:**
  - Rastgele token, 30 gün.
  - `vla_session` çerezinde HttpOnly ve SameSite=Lax; https arkasında `Secure`.
  - Veritabanında sadece token'ın özeti tutulur.
  - Şifre değişince bütün oturumlar kapanır; bu cihaza yeni bir oturum verilir.
- **Başka siteden yazma:** `Origin` başlığı `Host` ile uyuşmayan yazma istekleri, hiçbir route çalışmadan reddedilir.

## Gerekçe ve alternatifler

- **İTÜ SSO / OAuth:** en iyisi olurdu ama izin ve dış bağımlılık ister. Hesap modeli (`users.uuid`) sonradan SSO'ya bağlanabilecek şekilde tutuldu.
- **JWT oturumu:** iptal etmek zor. Sunucuda tutulan oturum, şifre değişince anında kapatılabilir.
- **Açık kayıt:** lab dışından hesap açılabilir; davet bunu kapatır.
- **argon2:** ek bağımlılık. Python'un `hashlib.scrypt`'i yeterince güçlü.

## Sonuçlar

- Şifre sıfırlama, iki adımlı giriş ve e-posta yok. Sıfırlama yönetici tarafından elle yapılır (OPERATIONS.md).
- `users`, `sessions` ve `invites` tablolarını uygulama rolü okuyamaz. Giriş işlemleri sistem bağlantısıyla yapılır (ADR-0006).
- Testler: `backend/tests/test_accounts.py`.
