# Mimari Boşlukları Yol Haritası — docket ↔ banka hedef mimarisi

**Kaynak:** `agentic-framework-mimari.html` (sürüm 1 · 25 Kasım 2026)
**Tarih:** 17 Aralık 2026
**Goal:** Hedef mimarinin docket'in sahiplenebileceği boşluklarını, pilotun ihtiyaç sırasına göre
kapatmak: politika ihracı yedi kuralın tamamını taşısın, acil durdurma ve onay semantiği dokümanla
aynı yetkileri konuşsun, "kimin adına" denetim izine girsin.

**Bugünkü taban (ölçülmüş):** docket-server **0.7.2** (56 API yolu, 24 migration), CI'da
**622 test** / 6 skip (yerelde opa+cosign yokken 614 / 14), %92 kapsam; docket-sdk 0.1.4,
docket-runner 0.1.3, docket-evalkit 0.1.1; dört paket **740 test**.

**Kapsam ilkesi.** docket bir karar noktası (PDP) değil: kaydı, kanıtı ve politikayı üretir; kararı
ve veri düzlemini geçit uygular. Bir boşluk registry'de "alan + denetim + politika" olarak
karşılanabiliyorsa docket'in işidir. Çağrı anında taint, maskeleme, kota, onay token'ı gibi bir
şey gerektiriyorsa geçidin işidir ve bu plan docket'e o bileşeni yazmaz — sadece arayüzünü tarif eder.

---

## Özet

| # | Boşluk | Doküman karşılığı | Faz | Tahmin |
|---|---|---|---|---|
| G-1 | Araç kataloğunda yetenek alanları yok: okuma/yazma, veri sınıfı, sürüm | "Her yetenek bir manifestle kayda girer: ne yaptığı, okuma mı yazma mı, döndürdüğü alanların veri sınıfı, sahibi, sürümü" | 1 | 1–2 gün |
| G-2 | Manifestte `allowed_callers` ve `pilot_groups` yok | "Her agent'ın manifestinde onaylı çağıranlar / pilot grubu" | 1 | 1–2 gün |
| G-3 | İhraç edilen politika yalnız kural 1'i taşıyor (araç listesi); 2, 3, 4, 5, 7 yok | "Politika motoru: yedi kural" | 1 | 4–5 gün |
| G-4 | Yedi kuralın izin/ret/onay semantiği koşturulmuş kanıtla sınanmıyor | "Kurallar testten geçer" | 1 | 2 gün |
| G-5 | Dondurmayı yalnız `security` rolü tetikliyor; çözmeyi tek aktör yapıyor | "Tetikleyenler: sahip ekip, nöbetçi, SOC; yeniden açma sahip + güvenlik onayı" | 2 | 3–4 gün |
| G-6 | Onay her promosyonda zorunlu; "yalnız yetki/risk değiştiyse onay" yok | "Prompt değişikliği yeni paket + test; insan onayı yalnız yetki veya risk seviyesi değiştiğinde" | 2 | 2–3 gün |
| G-7 | Bulut izni (`cloud_allowed`) ve rol etiketli onay yok; model sürümü sabitlenmiyor | "'Buluta çıkabilir' iznini güvenlik ve uyum birlikte verir; model sürümü tarihiyle sabitlenir" | 2 | 3–4 gün |
| G-8 | Denetim kaydında "kimin adına" yok; token exchange cevabı bankada | "Kimin adına çalışıldığı her denetim kaydında yer alır; RFC 8693 destekliyor mu?" | 3 | 2–3 gün + spike |
| G-9 | Gateway için dondurma/grant zorlama referansı ve konformans testi yok | "İki geçit de her çağrıda listeye bakar" | 3 | 2–3 gün |
| G-10 | Denetim arşivi imzalı kökle paketlenmiyor | "Değiştirilemez ve uzun süreli kayıt; WORM arşiv var mı?" | 4 | 1–2 gün |
| G-11 | TypeScript SDK repoda var, npm'de yayınlanmadı | "Ortak SDK; Python dışındaki diller için önemli" | 4 | 1 gün (npm anahtarına bağlı) |

Toplam kaba tahmin: **24–33 geliştirici-günü** (tek geliştirici, ~5–7 hafta; geçit/IdP
cevaplarını beklemeden yapılabilen kısım Faz 1–2: ~17–23 gün).

---

## Faz 1 — Politikayı yedi kurala çıkar (pilot bloğu)

Pilotun kapısında koşacak politika bugün yalnız "ajan şu araçları şu ortamda kullanabilir" diyor.
Dokümanın yedi kuralından **1** bu metinden, **6** docket'in `freeze` mekanizmasından geliyor;
**2, 3, 4, 5, 7** ne manifestte ne ihraç edilen politikada var. Bu faz onları docket'in ürettiği
politikaya taşır — koşulların hangi bağlam alanlarına bakacağını belgeleyerek. Uygulama yeri geçit.

### 1.1 Katalog: yetenek alanları (G-1)

- **Ne:** `tool_catalog` / `catalogs/tools.yaml` kayıtlarına `kind: read|write`, `data_class`
  (ör. `public`, `internal`, `confidential`, `pii`) ve `version` alanları; `GET /v1/catalogs/tools`
  bunları döndürür.
- **Neden:** Kural 2 ("Seviye 2 yazma işlemi → onay") aracın yazma olduğunu bilmeden yazılamaz.
  Doküman "yetenek manifesti"nin döndürdüğü alanların veri sınıfını istiyor; bugünkü kayıt
  `name, owner, description, required_scopes, server, schema_hash` ile sınırlı.
- **Dosyalar:** `sql/025_capability_metadata.sql` (yeni), `src/agent_registry/store/catalogs.py`,
  `src/agent_registry/service/catalogs.py`, `src/agent_registry/api/routes_governance.py`,
  `catalogs/tools.yaml`, `tests/test_catalogs.py`, `tests/test_policy_export.py`.
- **Test:** alanlar kaydedilir/okunur; bilinmeyen `kind`/`data_class` 422; eski satırlar `NULL` ile
  yaşar (migration additive); `GET` çıktısında alan adları sözleşmede.
- **Tahmin:** 1–2 gün. **Bağımlılık:** yok.

### 1.2 Manifest: `allowed_callers`, `pilot_groups` (G-2)

- **Ne:** `AgentManifest`'e iki opsiyonel alan: `allowed_callers: list[str] | None`,
  `pilot_groups: list[str] | None`. `None` ise kanonik JSON'da hiç görünmez (mevcut sürümlerin
  `manifest_hash`'i değişmez — `skills` alanının kullandığı kalıp).
- **Neden:** Doküman çağıranın yalnız manifestteki listede olduğunda ajanı çağırabileceğini ve
  pilot grubunun (Kural 7) bir liste olduğunu söylüyor. Registry alanı taşır ve denetler; listeye
  uymayı gateway zorlar (`gate.py` yalnız varlık/şekil denetler — yanılsama yaratmamak için bu
  ayrım README'ye yazılır).
- **Dosyalar:** `agent-registry-sdk/src/docket/manifest.py` (+ parite testi `sdk/typescript`),
  `src/agent_registry/gate.py` (çağıran adları için yeni `callers` kataloğu ya da mevcut `teams`
  içinde "caller" kaydı — karar: **yeni `catalogs/callers.yaml`**, çünkü çağıran bir ekip değil,
  bir sistem), `catalogs/callers.yaml`, `tests/test_manifest.py`, `tests/test_gate.py`.
- **Test:** alanlar opsiyonel; boş liste reddedilir ("tanımsız = izin yok" ilkesi); manifestte
  olmayan çağıran gate'te düşer; eski manifest hash'leri sabit kalır (`tests/test_manifest.py`
  hash çivisi).
- **Tahmin:** 1–2 gün.

### 1.3 Politika ihracı: kural 2, 3, 4, 5, 7 koşulları (G-3)

- **Ne:** `src/agent_registry/service/policy_export.py` hem Cedar hem Rego için koşullar üretir:
  - **Kural 2:** ajanın kritikliği (registry kaydında var) = `level2` **ve** araç `kind == write`
    ise `permit` yerine koşullu `forbid`/`deny` — onay çağrı öncesi alınmalı; politika bunu
    "onaysız yazma yok" olarak ifade eder (`context.approval_ids` boşsa ret).
  - **Kural 5:** hedef ortam `sandbox` ise `data_class`/`production: true` araçlara `forbid`.
    (`context.env` zaten koşul; araç tarafı etiket 1.1'den geliyor.)
  - **Kural 7:** manifest `pilot_groups` taşıyorsa `context.pilot_group in [...]` koşulu.
  - **Kural 3:** `context.tainted == true` iken `write` veya `egress` aksiyonu reddedilir
    (onay `context.approval_ids` ile).
  - **Kural 4:** `context.batch_records <= 1000` (eşik politika girdisi, sabit değil).
- **Bağlam sözleşmesi:** `docs/policy-export.md`'ye geçidin sağlamak zorunda olduğu alan listesi:
  `env, version, scopes, criticality, tainted, batch_records, pilot_group, approval_ids`.
  `target=agentcore` bu koşulların `principal`e değil `context`e bakamayacağı için yalnız kural 1
  ve 5'i taşır — dokümana yazılır (dürüstlük: AgentCore'da koşul yok).
- **Dosyalar:** `src/agent_registry/service/policy_export.py`, `tests/test_policy_export.py`,
  `tests/test_policy_semantics.py`, `docs/policy-export.md`, `docs/openapi.json` (yanıt şeması
  `policy_hash` değişmez, metin değişir → çivili testler güncellenir).
- **Test:** determinizm (aynı girdi = aynı `policy_hash`); eski manifestler için metin yalnız alan
  taşımadıkları sürece sade kalır; `opa eval` + `cedar authorize` ile her kural için izin / ret /
  onay senaryosu (yerelde opa yoksa skip artar — sayı koşudan sonra raporlanır).
- **Tahmin:** 4–5 gün.

### 1.4 Yedi kuralın semantik testleri (G-4)

- **Ne:** `tests/test_policy_semantics.py`'ye kural 2–5 ve 7 için koşturulmuş testler: her biri
  "izin", "ret", "onay olmadan ret, onayla izin" üçlüsüyle; Rego için `opa eval`, Cedar için
  `cedar authorize --context <dosya>` (mevcut testlerin kalıbı).
- **Neden:** "Kurallar testten geçer ve onayla değişir" dokümanın açık şartı; politika metni
  test edilmeden yayımlanırsa ihraç sadece bir belge olur.
- **Tahmin:** 2 gün (1.3 ile iç içe).

**Faz 1 bitti sayılması için:** yedi kuralın yedisi de ihraç edilen Cedar ve Rego politikasında
koşturulmuş testle kanıtlı; `docs/policy-export.md` bağlam sözleşmesini listeliyor; site/deck
test sayıları koşu sonrası güncel.

---

## Faz 2 — Yetki ve onay semantiği

### 2.1 Dondurma yetkisi: sahip ekibi dondurur, çözmeyi iki aktör açar (G-5)

- **Ne:** `:freeze` bugün yalnız `security` rolünde. Ek olarak ajanın sahibi ekibin `publisher`
  anahtarı kendi kiracısındaki ajanı dondursun (`require_tenant` zaten var). `:unfreeze` iki adım:
  sahip ekip `POST …:request-unfreeze` (talep, TTL'li) → `security` `POST …:unfreeze` onaylar;
  tek aktörün çözmesi `409 second_approver_required`.
- **Neden:** Doküman tetikleyicileri "sahip ekip, platform nöbetçisi, SOC"; yeniden açmayı "sahip
  ekip ve güvenlik ekibinin birlikte onayı". Bugünkü tek-rol modeli bunun ikisini de karşılamıyor.
- **Dosyalar:** `sql/026_unfreeze_approval.sql` (yeni; `promotion_approval` kalıbı), `store/freeze.py`,
  `service/freeze.py`, `api/routes_freeze.py`, `cli.py` (`docket unfreeze --request`), `web/app.js`
  (düğme iki adıma göre), `tests/test_freeze.py`.
- **Test:** sahip ekip freeze ✓, başka kiracı 403, sahip kendi ajanını açamaz 409, güvenlik
  talebi onaylar 200, TTL geçmiş talep 409, her adım audit + webhook (`agent.freeze`,
  `agent.unfreeze` olayları zaten audit'ten üretiliyor).
- **Tahmin:** 3–4 gün.

### 2.2 Değişiklik sınıfına göre onay (G-6)

- **Ne:** `promote` anında aday manifest, etkin sürümün manifestiyle karşılaştırılır:
  **yetki değişikliği** = `tools`, `skills`, `data_scopes`, `model_policy`, `owner`, `tenant`,
  `human_gate` alanlarından biri değişti; **içerik değişikliği** = yalnız `purpose`, `evals`, `sla`,
  `retirement`, `version` değişti (prompt manifestte değil — docket prompt saklamaz;
  bu sınıflandırma manifestin görebildiği kadarıdır, README bunu böyle söyler).
  Yeni kurumsal politika kuralı `approvals_on_content_change: bool = true`. `false` ise içerik
  değişikliği gate'ten geçince onaysız yayımlanır ve audit'e `approval_skipped: content_only`
  yazılır. **Varsayılan bugünkü davranış (her zaman onay).**
- **Dosyalar:** `src/agent_registry/policy.py` (`diff_class`, kural kaydı),
  `service/lifecycle.py` (`promote_version` içinde sınıf hesabı), `gate.py` (yanıt `change_class`),
  `tests/test_approvals.py`, `tests/test_policy.py`.
- **Test:** prompt-yalnız (manifestin içerik alanları) değişimi onaysız geçer **yalnız** politika
  izin verdiyse; araç listesi değişimi her zaman onay bekler; `approval_skipped` audit kaydı;
  ilk sürümde (etkin sürüm yok) daima onay.
- **Tahmin:** 2–3 gün.

### 2.3 Bulut izni + rol etiketli onay (G-7)

- **Ne:** Manifeste `cloud_allowed: bool = False`. `gate.py` model kataloğuna bakar:
  `provider: cloud` model kullanan ajan `cloud_allowed: true` değilse düşer ("buluta çıkabilir
  izni"). Kurumsal politika kuralı `required_approver_roles: {change: [rol,…]}`: örn.
  `cloud_allowed` veya `data_scopes` değişince onayların en az biri `security`, biri `compliance`
  rolünden. `approve_promotion` aktörün rollerini denetler; eksikse `409 role_required`.
- **Neden:** "Bulut modeller yalnız manifestinde 'buluta çıkabilir' izni olan agent'lara açılır" ve
  "izni güvenlik ve uyum ekipleri birlikte verir" — bugün onay sayısı kritikliğe bağlı, role değil.
- **Dosyalar:** `manifest.py` (+ TS paritesi), `gate.py`, `policy.py`, `service/lifecycle.py`,
  `api/routes_governance.py` (onay ucu rol okur; OIDC claim'lerinde roller zaten var),
  `tests/test_gate.py`, `tests/test_approvals.py`.
- **Test:** cloud model + `cloud_allowed: false` → gate düşer; aynı değişiklik iki rolsüz onayla
  geçmez; iç model etkilenmez; mevcut manifestler etkilenmez (alan opsiyonel).
- **Tahmin:** 2–3 gün.

### 2.4 Model sürümünü sabitleme (G-7)

- **Ne:** Model kataloğu kaydı `version` + `released_at` taşır (bugün `name, provider, note`).
  `gate.py` manifestteki her model adının katalogdaki **o** girdiye karşılık geldiğini ve
  `rolling: true` gibi sabitlenmemiş bir girdi kullanılmadığını denetler.
- **Dosyalar:** `catalogs/models.yaml`, `sql/025_capability_metadata.sql` (model tablosu alanı),
  `gate.py`, `service/catalogs.py`, `tests/test_gate.py`, `tests/test_catalogs.py`.
- **Tahmin:** 1 gün (2.3 ile aynı migration).

**Faz 2 bitti sayılması için:** dondurma/çözme çift aktörlü; onay sınıfı ve rol denetimi
politikaya bağlı ve varsayılanlar bugünkü davranışı koruyor; cloud izni ve model sabitleme
gate'te kanıtlı.

---

## Faz 3 — Kimin adına ve gateway sözleşmesi

### 3.1 `subject`: denetim kaydında "kimin adına" (G-8)

- **Ne:** `resolve` ve `attest` uçlarına opsiyonel `subject_type` (`customer|employee|system`) +
  `subject` (takma adlı kimlik) alanı; `version.resolve` / `run.attest` audit kaydının `detail`'ine
  yazılır, attestation satırında `subject_type` kolonu. Token'ın kendisi hiçbir yere yazılmaz
  (dokümanın kuralı). `AgentManifest`'e dokunulmaz.
- **Neden:** Doküman "kimin adına çalışıldığı her denetim kaydında yer alır" diyor; bugünkü
  denetimde yalnız çağıran anahtarın aktörü var, son kullanıcı yok.
- **Dosyalar:** `sql/027_subject.sql`, `service/resolve.py`, `api/routes_runtime.py`,
  `docket/runtime.py` (`attest(..., subject=…)`), `tests/test_attestation.py`, `tests/test_audit_pagination.py`.
- **Test:** subject'siz çağrı değişmez; subject audit'te görünür; çok kiracılı anahtar başka
  kiracıya subject yazamaz; token alanı kabul edilmez (gövdede `token` → 422).
- **Tahmin:** 2–3 gün.

### 3.2 Token exchange karar kapısı (spike)

- **Ne:** Banka IdP'sinin RFC 8693 desteği netleşince: A (değişim) ise `auth.py` OIDC yolunda
  `act`/`may_act` claim doğrulaması + subject zorunluluğu; B (aynı token, yalnız okuma) ise
  dokümanın B seçeneği için `data_scopes` içinde yazma kapsamı olan manifestin reddi.
- **Durum:** **dış bağımlılık** — cevap yoksa kod yazılmaz; 0,5 günlük spike cevabı alır, karar
  kaydı `docs/plans/`e düşer.
- **Tahmin:** cevap sonrası 1–2 gün (A) veya 0,5 gün (B).

### 3.3 Gateway uyum paketi (G-9)

- **Ne:** `agent-registry-sdk` içinde küçük bir referans middleware (`docket.gateway.GateCheck`):
  her araç çağrısında (a) süreli önbellekli `/v1/frozen` + revocations listesini okur,
  (b) imzalı grant kapsamını doğrular, (c) `tainted` / `batch_records` / `pilot_group` /
  `approval_ids` bağlamını politika motoruna geçirir; registry'ye ulaşamazsa
  `revocation_max_stale_seconds` sonrası fail-closed. Yanında `docs/gateway-adapter.md`:
  LiteLLM hook, Envoy ext_authz ve Cedar/OPA örnekleri; **politika motoru ve taint tespiti bu
  paketin işi değil** — paket yalnız sözleşmeyi ve dondurma/grant zorlamasını taşır.
- **Dosyalar:** `agent-registry-sdk/src/docket/gateway.py` (yeni), `tests/test_gateway_helper.py`,
  `docs/gateway-adapter.md`, `examples/` altında bir FastAPI örneği (mevcut
  `test_grant_fastapi_example.py` kalıbı genişler).
- **Test:** freeze edilmiş ajan çağrısı 423/403 döner; registry kesilince TTL dolunca ret;
  kapsam dışı araç ret; bağlam politika motoruna iletilir; önbellek TTL'i.
- **Tahmin:** 2–3 gün.

---

## Faz 4 — Arşiv ve paketleme

### 4.1 İmzalı denetim arşivi (G-10)

- **Ne:** `docket archive-audit` her koşuda JSONL'in yanına `archive.manifest.json` yazar:
  satır sayısı, son `audit_id`, o andaki imzalı kök (`/v1/transparency/root` yanıtı) ve dosya
  özeti. Arşivin WORM'a teslimi operasyonel; docket yalnız "bu dosya o gün bu köke kadardı"
  kanıtını üretir.
- **Dosyalar:** `cli.py` (`cmd_archive_audit`), `tests/test_archive.py`, `docs/operations.md`.
- **Test:** manifest kökü uca eşit; satır sayısı dosyayla eşit; arşiv sonradan bozulursa doğrulama
  düşer.
- **Tahmin:** 1–2 gün.

### 4.2 TypeScript SDK yayını (G-11)

- **Ne:** Repodaki TS paritesi (13 test) npm'e yayınlanır (`docket-sdk` paketi, `publish.yml`
  token'sız OIDC ya da `NPM_TOKEN`). **Blokaj:** `npm whoami` → `ENEEDAUTH`; anahtar kullanıcıda.
- **Tahmin:** 1 gün (anahtar gelince).

---

## Yapılmayacaklar (docket dışı) ve devir sözleşmesi

| Mimari bileşen | Kimin işi | docket'in verdiği arayüz |
|---|---|---|
| LLM geçidi (LiteLLM), günlük/aylık bütçe %80/100/120 | LiteLLM / platform | `model_policy.budget_usd_per_task`, runner'ın görev başına bütçe kesmesi, `/v1/spend` raporu |
| Araç geçidi veri düzlemi: taint, maskeleme, istek kotası, onay token'ı | geçit ürünü (karar bekliyor) | `/policy` (Cedar/Rego), `context.*` sözleşmesi (Faz 1.3), `GateCheck` paketi (3.3) |
| Kimlik / IdP, RFC 8693 | banka IAM | OIDC doğrulama (HS256/JWKS, `src/agent_registry/auth.py`), `subject` (3.1) |
| Bellek (Oracle), içerik deposu, telemetri arka ucu | platform / ilgili proje | runner OTel span'ları (`docket_runner.otel`), `/metrics` |
| İnsan onayı akışı (BPM), müşteri onayı | BPM | promosyon onayı uçları (`approve_promotion`, 2.3 rol denetimi) |
| K8s ağ politikaları, Jenkins, SIEM/WORM, kasa, tedarik zinciri, kırmızı takım | güvenlik / platform | yalnız kanıt: attestation, imzalı arşiv (4.1), `mcp.lock.json` |

## Karar bekleyenler (banka tarafı)

1. IdP RFC 8693 destekliyor mu? (3.2'yi açar/kapatır)
2. Araç geçidi: mevcut API gateway + katman mı, ayrı ürün mü? (1.3 koşullarının koşacağı motor)
3. BPM'in onay API'si var mı? (docket'in onayından bağımsız; yalnız entegrasyon noktası)
4. SIEM / WORM arşivi var mı? (4.1'in teslim hedefi)
5. Kasa ürünü var mı? (webhook/signing anahtarlarının rotasyonu)
6. Banka dokümanındaki "BDDK en az 5 yıl" ifadesinin kaynağı: ikincil kaynakta 5 yıl **SPK**
   tebliğine ait; BDDK/TCMB için 3 yıl geçiyor — hukuk teyidi ve doküman düzeltmesi.

## Her faz için DoD (sablon)

- Task başına: failing test → kod → test → `uv run ruff check .` + `ruff format --check .` +
  `uv run mypy src` temiz.
- Tam suite koşusu sonrası sayı **koşudan** yazılır; CI'da 6 skip (opa/cosign), yerelde 14
  (opa/cosign yoksa). Sayı README + `docs/announcements` + site (`index.html`, `en.html`) +
  `deck/build.py` + PDF ile birlikte güncellenir.
- Yeni migration `sql/0NN_*.sql` idempotent; `tests/conftest.py::_clean` listesine tablo eklenir.
- Politika metni değişen task'larda `policy_hash` çivili testleri aynı commit'te güncellenir;
  `docs/openapi.json` yeniden üretilir.
- Sürüm: politika ihracı davranışı değiştiği için Faz 1 **0.8.0** (minor), diğerleri patch.
- CHANGELOG'da her madde "eski davranış neydi, yeni ne" diye yazılır.

## Riskler ve ödünler

- **Yeni manifest alanları eski hash'leri bozabilir.** `None` = "JSON'da yok" disiplini korunur;
  `tests/test_manifest.py` hash çivisi her alan eklemesinde koşar.
- **Politika metni büyürken determinizm.** Yeni koşullar sıralı ve sabit haritalardan üretilir;
  zaman damgası yok; aynı girdi = aynı `policy_hash` testi korunur.
- **`allowed_callers` registry'de zorlanamaz.** Alan taşınır, gate denetler, politikaya yazılır;
  uygulama gateway'de. README bunu "registry kanıt üretir, geçit uygular" diye açıkça söyler —
  aksi halde belge, olmayan bir koruma vaat eder.
- **Varsayılanları şimdilik değiştirmemek.** 2.2'deki onaysız geçiş ve bulut izni varsayılan
  olarak kapalı; mevcut kurulum davranışı bozulmaz.
- **AgentCore hedefi koşul taşıyamaz.** `target=agentcore` yalnız kural 1/5'i verir; dokümanda
  ve `docs/policy-export.md`'de bu sınır yazılı kalır.
- **Tahminler ölçülmemiştir** — "2–3 gün" satırları plan tahminidir; ilk task'ta gerçekleşen
  süre gözden geçirilip plan güncellenir.

---

## Uygulama durumu (18 Aralık 2026, 0.10.2)

- **Faz 1 — bitti.** 1.1–1.4 uygulandı: katalog üst verisi (`025_capability_metadata.sql`),
  `allowed_callers`/`pilot_groups` + on üçüncü `callers` kontrolü, ihraç edilen Cedar/Rego
  politikasında kurallar 2, 3, 4, 5, 7, `batch_limit` sorgu parametresi, `docs/policy-export.md`
  bağlam sözleşmesi; `tests/test_policy_semantics.py` 29 koşturulmuş testle (opa + cedar) yeşil.
- **Faz 2 — bitti.** 2.1 çift aktörlü çözme (`unfreeze_request`, `026_governance.sql`), 2.2
  değişiklik sınıfına göre onay (`approvals_on_content_change`), 2.3 `cloud_allowed` + rol
  etiketli onay (`required_approver_roles`, `promotion_approval.approver_roles`), 2.4 model
  sabitleme + bulut denetimi (gate `models` kontrolü).
- **Faz 3 — bitti.** 3.1 `subject`: `resolve`/`attest` üzerinde opsiyonel `subject_type` + `subject`
  (`027_subject.sql`; audit `detail` + `runtime_attestation` sütunları; `token` gövdede/query'de 422,
  ikilinin yarısı 422; kiracı denetimi). 3.2 RFC 8693 spike karar kaydı:
  `docs/plans/2026-12-18-token-exchange-spike.md` — kod banka cevabına bağlı (A: `act`/`may_act` +
  zorunlu subject, B: yazma kapsamlı manifestin kullanıcı bağlamında reddi). 3.3 `GateCheck`:
  `agent-registry-sdk/src/docket/gateway.py` (SDK 0.2.0), 13 yardımcı test + 6 örnek testi,
  `docs/gateway-adapter.md`, `examples/gateway_adapter.py`.
- **Faz 4 — 4.1 bitti, 4.2 anahtar bekliyor.** 4.1 imzalı arşiv: `docket archive-audit` JSONL'in
  yanına `archive.manifest.json` yazıyor (dosya sha256, satır sayısı, son audit_id, imzalı kök);
  `docket verify-archive` dosyayı ve kök imzasını denetliyor, bozuk arşivde 2 ile çıkıyor
  (`src/agent_registry/archive.py`, 21 test). 4.2: TS paketi derleniyor ve 13 testi yerelde
  geçiyor, `.github/workflows/publish-npm.yml` eklendi; `npm whoami` hâlâ `ENEEDAUTH` — npm
  hesabındaki org + granular token (veya `NPM_TOKEN` sırrı) kullanıcıda.
- **0.10.1–0.10.2 kapanışı.** Sürüm **0.10.2**, SDK **0.2.0**, runner **0.1.4**, evalkit **0.1.2** — dördü
  PyPI'da; runner/evalkit pinleri `docket-sdk>=0.2.0,<0.3` yapıldı (pinsiz dörtlü kurulum en güncel
  sürümlere çözülüyor). UI unfreeze iki kişili akışa uyduruldu (ilk basış talep açar, farklı güvenlik
  anahtarı onaylar), katalog okuma uçları kapının gördüğü birleşimi `source` ile döndürüyor,
  imaj GHCR'ye etiketle yayımlanıyor (`publish-image.yml`, SDK `refs/tags/v0.2.0`).
- **Dağıtım dokümanı + Helm chart (0.10.2 hattı).** `docs/deploy.md` tüm yolları kapsıyor:
  Docker Compose, PyPI wheel'leri, GHCR imajı, kaynak checkout, kind ve üretim Kubernetes (gömülü
  veya dış Postgres, isteğe bağlı Ingress, admission webhook). Chart `init-db` initContainer'ı,
  `/readyz`, HTTPS admission webhook + otomatik CA (upgrade'de reuse), opsiyonel Postgres
  StatefulSet'i içeriyor; `helm lint`/`helm template` CI'da koşuyor. `kind` v1.30'da kurulum,
  migration, UI, webhook deny/allow ve upgrade doğrulandı (chart `appVersion`/imaj etiketi
  `pyproject.toml` ile testte eşit).
- **Açık kalan tek iş 4.2 npm yayını** (kullanıcı hesabındaki org + granular token / trusted
  publisher). 3.2 banka IdP'sinin RFC 8693 cevabını bekliyor — kod bu reponun işi değil.
- Ölçülen: sunucu **708 geçti / 6 atlandı** (714; skip yalnız cosign/OTel ikilileri bu makinede yok —
  CI `test` ve `otel` işlerinde kurulup koşuyor), dört paket **843 test**, migration **27**, gate
  **13 kontrol**, sürüm **0.10.2**, SDK **0.2.0**.
