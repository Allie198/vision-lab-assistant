# 0006. Paylaşım Postgres row-level security ile zorlanır

- Durum: Kabul
- Tarih: 2026-12-12

## Bağlam

Makaleler üç düzeyde paylaşılıyor: tüm lab, seçilen gruplar, yalnızca sahibi. Notlar da ortak ya da yazara özel olabiliyor. Bir makale birçok yoldan okunur: liste, detay, kelime araması, vektör araması, soru kaynakları, grup akışı, ilgili makaleler. Her yola elle `where` eklemek, birinin bir gün unutulması demek.

## Karar

- Kişi adına yapılan her sorgu bir işlem içinde `set local role vla_app` ve `set_config('app.user_id', uid, true)` ile çalışır (`_as(uid)`).
- `papers`, `chunks`, `notes`, `groups`, `group_members`, `paper_groups` tablolarında RLS politikaları var. Politikalar `app_uid()` ile kişiyi okur.
- Karmaşık kontroller `SECURITY DEFINER` yardımcılarla yapılır: `is_member`, `owns_group`, `owns_paper`, `can_see_paper`. Böylece politikalar birbirini özyinelemeli çağırmaz.
- `vla_app` hesap tablolarını okuyamaz. Sadece `users` tablosunun kimlik ve ad sütunlarını okuyabilir.
- Uygulama da sahiplik kontrolü yapar (silme, paylaşım), ama asıl güvence veritabanıdır.

## Gerekçe ve alternatifler

- **Uygulama filtreleri:** her yeni sorgu bir sızıntı fırsatı.
- **Kişi başına veritabanı rolü:** rol yönetimi ve bağlantı havuzu karmaşıklaşır. Tek rol + oturum değişkeni aynı güvenceyi verir.
- **Ayrı şema ya da veritabanı:** gruplar arası paylaşımı imkansız kılar.

## Sonuçlar

- `set local` ve `set_config(..., true)` işlem bitince silinir. Havuzdaki bir bağlantı önceki kişinin kimliğini taşımaz.
- RLS'te yöneticiye istisna yok. Yönetici de başkasının gizli makalesini göremez.
- RLS dışında kalan her yapı (AGE grafiği gibi) kendi kuralını belgelemek zorunda (ADR-0007).
- **Her okuma yolu bir sızıntı testi ister.** B'nin gizli verisini koy, A'nın onu almadığını doğrula. Testler `test_sharing.py` ve `test_graph.py` içinde; biri doğrudan veritabanı seviyesinde `_as` ile dener.
