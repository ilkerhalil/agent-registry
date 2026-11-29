# Agent Registry — Claude Code Configuration

## What this is

Ajan manifestlerini **değişmez sürümler** olarak saklayan, **imzalı** olarak çalışma zamanına
çözen ve tüm eylemleri **append-only** denetim izine yazan küçük bir servis.

Tez: *registry bir katalog değil, çalışma zamanının tek doğruluk kaynağıdır.*

Tasarım gerekçeleri `PLAN.md`'de. Kod yazmadan önce orayı oku.

## Rules

- Do what has been asked; nothing more, nothing less.
- Read a file before editing it.
- Never commit secrets. `.env` gitignore'da; `.env.example` güncel kalır.
- Keep files under 500 lines. Büyüyen modülü böl, yeni katman uydurma.
- No ORM. SQL açık ve okunur kalır (psycopg3, parametreli).
- Her davranış değişikliği test ister. Commit öncesi: `uv run pytest` + `uv run ruff check .`
- Commit mesajı conventional commit (`feat:`, `fix:`, `docs:`, `test:`). `Co-Authored-By` ekleme.
- Başka projelere dokunma. Bu depo `/home/ilker/projects/agentic-framework` dışına yazmaz.

## Invariants — bunlar bozulursa tasarım çöker

1. **Manifest satırı değişmez.** Yeni sürüm = yeni satır. DB trigger'ı (`agent_version_immutable`)
   bunu zorlar; trigger'ı zayıflatma.
2. **Ajan başına tek aktif sürüm (prod).** `agent_version_one_active` kısmi unique index'i korur;
   uygulama katmanında da kontrol edilir. Ortam bazlı çözümleme `deployment` tablosundan yapılır:
   ajan + ortam + bölge başına tek aktif deployment (`deployment_one_active`); ayrıca bölge
   başına tek canary deployment (`deployment_one_canary`).
3. **`resolve` imzasız dönmez.** İmza `build_signed_payload()` gövdesi (`agent`, `tenant`,
   `version`, `env`, `region`, `manifest_hash`, `expires_at`) üzerinedir; runtime aynı biçimi
   doğrular. `grant` ayrıca imzalıdır. İmzayı opsiyonel yapma.
4. **`audit_event` append-only.** UPDATE/DELETE trigger ile reddedilir.
5. **Kapı fail-closed ve sunucu tarafında.** `run_gate()` içinde bir kontrol çalıştırılamıyorsa
   `passed=False`. "Bilmiyorum" asla "geçti" sayılmaz. `promote` kapıyı registry'de yeniden
   koşar; istemcinin gönderdiği `gate_results`'a güvenilmez.
6. **Kimlik doğrulama ve tenant izolasyonu zorunlu.** Her `/v1` ucu API anahtarı veya OIDC
   token'ı ister; roller ve kiracı kümesi denetlenir (`auth.require_role` / `auth.require_tenant`).
   İstemci başlıklarına güvenilmez; proxy mTLS başlıkları yalnız açıkça güvenilen TLS
   sonlandırıcı arkasında (`TRUST_CLIENT_CERT_HEADER`). Kimlik yapılandırılmamışsa sunucu başlamaz.
7. **Registry elle düzenlenmez.** Doğruluk kaynağı Git'teki manifestlerdir; registry onların
   indeksidir. "Kolaylık olsun" diye yazma ucu ekleme.
8. **Yeni uç = rol + tenant kontrolü.** `/healthz`, `/readyz` ve `/ui` (statik, veri içermeyen
   kabuk) dışında auth'suz uç eklenmez; rol seçimi
   `runtime` (okuma/resolve), `publisher` (yazma), `security` (block/audit) ile sınırlıdır.
9. **Prod dışı terfi prod'u değiştirmez.** `promote --env <prod-dışı>` sürümü `candidate` yapar,
   aktif (prod) sürümü deprecate etmez; resolve ortamın deployment'ını döndürür. Durum
   `deprecated`/`retired`/`blocked` olunca tüm deployment'lar kapatılır (DB trigger'ı
   deprecated→retired dışındaki geri dönüşleri reddeder).

## Mimari harita

```
src/agent_registry/
  manifest.py    pydantic şema · kanonik JSON · sha256 (değişmez sözleşme)
  signing.py     HMAC-SHA256 imza · kid'li rotasyon biçimi
  signers.py     HMAC/Cosign backend'leri
  grants.py      kapsam bazlı kısa ömürlü grant (resolve yanıtında)
  states.py      yaşam döngüsü geçiş kuralları (tek kaynak)
  store.py       SQL erişimi — iş kuralı YOK
  service/       iş kuralları: registry · lifecycle · resolve · catalogs · policies · webhooks
  auth.py        API anahtarı · OIDC · proxy mTLS · roller/tenant
  policy.py      policy-as-code değerlendirmesi
  webhooks.py    outbox teslimatı (imzalı POST)
  runtime.py     istemci SDK: doğrula, grant, önbellek, attest
  ui.py          salt-okunur HTML kabuk
  api.py         FastAPI uç noktaları (ince katman)
  gate.py        CI kapısı: 8 kontrol + (tanımlıysa) policy, DB'den bağımsız
  cli.py         serve · init-db · gate · agents · gc-artifacts · deliver-webhooks
sql/001..009         şema + trigger'lar (idempotent)
catalogs/            tools · models · teams (YAML yalnız yerel/CI geri düşüşü)
examples/            örnek manifest + eval sonucu
tests/               conftest DB'yi truncate eder; her test temiz başlar
```

Katman kuralı: **api → service → store**. API'de iş kuralı, store'da karar olmaz.

## Commands

```bash
docker compose up -d db                      # Postgres 16, port 5433 (5432 başka projede)
uv sync --extra dev
uv run agent-registry init-db                # şemayı uygular (idempotent)
cp .env.example .env                         # REGISTRY_API_KEYS dahil
uv run agent-registry serve --port 8100      # http://127.0.0.1:8100/docs
uv run pytest                                # 219 test
uv run ruff format . && uv run ruff check .
uv run agent-registry gate \
  --manifest examples/claim-triage.manifest.yaml \
  --eval-result examples/claim-triage.eval.json
```

DB olmadan testler koşmaz — `conftest.py` şemayı uygular ve tabloları truncate eder.

## Durum (2026-11-29)

M0–M7 tamam. v0.3 yol haritası `docs/plans/2026-11-29-feature-roadmap.md`'de; uygulandı:

```
219 test geçiyor · %91 kapsam · ruff temiz · CI yeşil
runtime authority: kid rotasyonu · resolve audit + attestation/kapsama · scope grant
kimlik: OIDC (JWKS/HS256) · güvenilen proxy mTLS
operasyon: rollback · ajan emekliliği · artefakt GC · envanter filtreleri · bölge/canary
yönetişim: kiracı katalogları · policy-as-code · dört göz onayı
entegrasyon: imzalı webhook outbox · salt-okunur /ui
```

## Sıradaki işler

- **Gerçek IdP ile OIDC e2e** — JWKS önbellek/anahtar rotasyonu ve claim eşlemesi saha testi.
- **Anahtar yönetimi CLI** — `agent-registry keys` ile kid üret/rotate; eski anahtarı emekliye ayır.
- **Metrik alarmları** — `runtime_coverage_ratio` düşüşü, `resolves_total` sıfırlanması,
  imza hatası artışı için Prometheus kuralları (Grafana panosu ayrı iş).
- **Webhook alıcı örneği** — imza doğrulayan küçük bir alıcı + kuyruk gözlemi.
- **Bölgesel fallback** — `region` için deployment yoksa `default`'a düşme politikası (şu an 404).
- **Ajan bazlı grant denetimi** — araç katmanında `verify_grant` kullanan örnek middleware.

## Yapma

- SQLAlchemy/ORM ekleme.
- Eval **çalıştırma** altyapısı yazma — bu depo yalnız sonucu kaydeder.
- Prompt/artifact depolama ekleme.
- Yazma arayüzü ekleme; `/ui` salt-okunur kalır.
- Public API şeklini `PLAN.md` güncellenmeden değiştirme.
- Testleri "geçsin diye" zayıflatma; kırılan test ya koddaki hatayı ya da yanlış varsayımı gösterir.
