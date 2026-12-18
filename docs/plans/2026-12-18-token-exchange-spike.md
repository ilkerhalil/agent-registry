# Token exchange karar kapısı — RFC 8693 spike

Tarih: 18 Aralık 2026 · Durum: **karar bekliyor (banka IdP'si)** · Kod: yok

Hedef mimari, ajanın kullanıcı adına çalıştığı her çağrının denetim kaydında görünmesini istiyor.
`subject_type` + `subject` (G-8, 0.9.0) bunu registry tarafında taşır; asıl soru, çağıranın kimliğini
IdP'nin nasıl vereceği: ajan kullanıcının token'ını **değiş tokuş** edecek mi (A), yoksa aynı token'la
yalnız okuma mı yapacak (B)?

## RFC 8693 ne sağlıyor

OAuth 2.0 Token Exchange (RFC 8693, Ocak 2020) bir yetkilendirme sunucusuna "bu token'ı, şu aktör
adına, şu hedef için başka bir token'a çevir" demeyi tanımlar:

- Grant türü: `urn:ietf:params:oauth:grant-type:token-exchange`.
- İstek parametreleri: `subject_token`, `subject_token_type`, `actor_token` (opsiyonel),
  `actor_token_type`, `resource`, `audience`, `scope`, `requested_token_type`.
- Yanıt: `access_token`, `issued_token_type`, `token_type`, `expires_in`, `scope`.
- **§4.1 `act` claim'i:** sonuç token'ın JWT'sinde isteyen aktörü (ajanı) taşır; kullanıcı `sub`dır.
  `actor_token` gönderilmediyse bu taklit (impersonation), gönderildiyse delegasyon olur.
- **§4.4 `may_act` claim'i:** subject token'daki claim, "şu taraf senin adına hareket edebilir"
  yetkisini önceden verir. Kaynak sunucu, token değişimini kabul etmeden önce bunu doğrulayabilir.

## Seçenek A — değişim (`act` / `may_act`)

Banka IdP'si token exchange'i destekler ve ajana kullanıcı adına `act` claim'li token verirse
docket'ta değişecekler:

1. `auth.py` OIDC yolunda `act` claim doğrulaması: `act` zinciri okunur, aktörün `roles`/`tenants`
   claim'leriyle birleştirilir; `act`'i olmayan token "kullanıcı adına" sayılmaz.
2. `may_act` doğrulaması: subject token'daki `may_act` bu ajanın `client_id`'sini içermiyorsa
   token'daki delegasyon reddedilir (403 `delegation_not_allowed`).
3. `subject` zorunluluğu: delegasyonlu token taşıyan `resolve`/`attest` çağrısı `subject_type` +
   `subject` olmadan geçmez (422). Subject token'ın `sub`'u ile eşleşiyorsa registry yalnız takma adı
   (`sub`) yazar; token'ın kendisi yazılmaz (bugünkü kural).
4. Test kapsamı: sahte IdP (JWKS + imzalı JWT) ile `act` var/yok, `may_act` uyumlu/uyumsuz,
   subject zorunluluğu, çok kiracılı anahtarın başka kiracıya subject yazamaması.

## Seçenek B — aynı token, yalnız okuma

IdP değişimi desteklemiyorsa yazma yüzeyi kapanır:

1. `data_scopes` içinde yazma kapsamı bulunan (`*:write` / `*:create` / `*:update` /
   `*:delete` — bankanın kapsam adlandırmasına göre sabit liste) manifest, kullanıcı bağlamında
   (subject taşıyan) `resolve`/`attest` çağrısında **reddedilir** (409 `write_not_allowed_in_readonly`).
2. Yalnız okuma kapsamlı ajanlar subject ile çalışmaya devam eder; yazma gerektiren ajanlar
   servis hesabıyla (subject'siz) çalışır ve denetim kaydında bu ayrım görünür.
3. Test kapsamı: yazma kapsamlı manifest + subject → 409; aynı manifest subject'siz → bugünkü
   davranış; okuma kapsamlı manifest + subject → 200.

## Bankaya sorulacaklar (karar için gerekli)

1. IdP RFC 8693 token exchange'i destekliyor mu (grant türü, `actor_token`, `requested_token_type`)?
2. Destekliyorsa sonuç token'ında `act` ve `may_act` claim'leri hangi adlarla çıkıyor; `sub` takma
   ad mı (kalıcı bir kimlik mi)? Token'lar JWT mi, opak mı?
3. Ajanın kullanıcı token'ına erişimi nasıl olacak (frontend → ajan API'si → registry)? Ajan kendi
   `client_id`'siyle `actor_token` gönderebiliyor mu?
4. Yazma kapsamlarının adlandırması sabit mi (ör. `claims:write`)? Okuma/yazma ayrımı scope
   adından güvenle çıkarılabilir mi?
5. Delegasyon zinciri en fazla kaç halka; eski token'ların saat kayması toleransı ne?

## Karar kuralı

- **A ise:** 1–2 gün; `act`/`may_act` doğrulaması + subject zorunluluğu (yukarıdaki A maddeleri).
- **B ise:** 0,5 gün; yazma kapsamlı manifestin kullanıcı bağlamında reddi (B maddeleri).
- **İkisi de değilse:** kod yazılmaz; README'de "kullanıcı adına çalışma IdP delegasyonu gerektirir,
  docket yalnız subject alanını taşır" sınırı yazılı kalır. `subject` alanı bugünkü haliyle
  (çağıranın beyan ettiği takma ad) değerli olmaya devam eder: denetim kaydında kimin adına
  çalışıldığı görünür, ama ajan bunu uydurabilir — bu yüzden **A/B kararı gelene kadar bu alan
  "beyan" sayılır, "kanıt" değil.**
