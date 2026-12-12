# 0004. İzleme servisi değiştirilmeden alındı; kimlik imzalı token ile

- Durum: Kabul
- Tarih: 2026-12-11

## Bağlam

Eski platformun `lab_monitor` servisi lab makinelerini SSH ile izliyor; testli ve kullanımdaydı. Bu uygulamada aynı işlev gerekiyordu. Servisin kendi rolleri, şeması ve güvenlik kuralları var (salt okunur ölçüm betiği, izinli ağlar, şifreli anahtarlar).

## Karar

- `monitor/` eski servisin kopyasıdır ve **değiştirilmez**. Aynı veritabanında kendi `monitor` şemasıyla çalışır.
- Tarayıcı servise doğrudan ulaşmaz. Backend `/api/monitor/*` isteklerini, sadece izinli yol ve sorgu değerleriyle geçirir.
- Backend her isteğe Ed25519 ile imzalı bir token ekler: `sub` = hesap uuid, `role` = `admin`/`member`, `auth_time`, `aud` = `lab-monitor`, ömür 60 saniye.
- Servis makine ekleme, anahtar yenileme ve kaldırma için son 5 dakikada girilmiş bir şifre ister. Backend bu durumda 403 döner; arayüz şifreyi yeniden sorar (`POST /api/auth/confirm`, `sessions.auth_at`'i günceller).
- **Hesaplar gelmeden önceki "yerel yönetici"nin kimliği** ilk açılan hesaba verildi (`FIRST_USER_UUID`). Önceden eklenen makineler görünmeye devam eder.

## Gerekçe ve alternatifler

- **Servisi yeniden yazmak:** güvenlik açısından olgunlaşmış kodu çöpe atmak olurdu.
- **Servisi backend'e gömmek:** SSH anahtarları ve ölçüm işçisi web süreciyle aynı yetkiye girerdi.
- **Paylaşılan gizli anahtarla HMAC:** servis tarafı imzalayabilecek bir anahtarı tutmak zorunda kalırdı. Asimetrik imzada servis sadece açık anahtarı bilir.

## Sonuçlar

- Eski platformdaki komut çalıştırma (`lab_exec`), masaüstü programı ve MCP aracı alınmadı; tabloları boş kalır.
- `monitor/` içinde satır sonları LF kalmalı. Ölçüm betiğinin özeti makinelerdeki `authorized_keys` satırında sabitli (`f3cf97a`).
- Servis güncellenirse eski platformdan kopyalanır, burada düzenlenmez.
