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
   manifesti ve kimlik kolonlarını dondurur; trigger'ı zayıflatma.
2. **Ajan başına tek aktif sürüm (prod).** `agent_version_one_active` kısmi unique index'i korur;
   uygulama katmanında da kontrol edilir. Ortam bazlı çözümleme `deployment` tablosundan yapılır:
   ajan + ortam + bölge başına tek aktif deployment (`deployment_one_active`); ayrıca bölge
   başına tek canary deployment (`deployment_one_canary`).
3. **`resolve` imzasız dönmez.** İmza `build_signed_payload()` gövdesi (`agent`, `tenant`,
   `version`, `env`, `region`, `manifest_hash`, `expires_at`) üzerinedir; runtime aynı biçimi
   doğrular. `grant` ayrıca imzalıdır. İmzayı opsiyonel yapma.
4. **`audit_event` append-only.** UPDATE/DELETE ve TRUNCATE trigger ile reddedilir
   (yalnız `registry.maintenance='on'` oturumunda bakım istisnası).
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
  grants.py      kapsam bazlı kısa ömürlü grant (audience + scopes)
  admission.py   Kubernetes validating webhook (pod → registry resolve)
  states.py      yaşam döngüsü geçiş kuralları (tek kaynak)
  store/         SQL erişimi — iş kuralı YOK (agents · versions · deployments ·
                 promotions · audit · catalogs · policies · webhooks · metrics)
  service/       iş kuralları: registry · lifecycle · resolve · catalogs · policies · webhooks
  auth.py        API anahtarı · OIDC · proxy mTLS · roller/tenant
  policy.py      policy-as-code değerlendirmesi
  webhooks.py    outbox teslimatı (imzalı POST)
  crypto.py      webhook sırlarının Fernet şifrelemesi
  middleware.py  gövde boyutu + süreç içi hız sınırı
  observability.py request-id · JSON erişim logu · opsiyonel OTel
  runtime.py     istemci SDK: doğrula, grant, önbellek, attest
  ui.py          salt-okunur HTML kabuk
  api/           FastAPI router'ları (core · runtime · governance · ops) + deps/schemas
  gate.py        CI kapısı: 8 kontrol + (tanımlıysa) policy, DB'den bağımsız
  cli.py         serve · init-db · gate · agents · report · gc-artifacts ·
                 deliver-webhooks · archive-audit · expire-approvals
sql/001..012         şema + trigger'lar (schema_migration defteriyle)
sdk/typescript/      bağımlılıksız istemci (imza + grant doğrulama)
ops/                 Prometheus alarmları · Grafana panosu · k6 betiği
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
uv run pytest                                # 308 test
uv run ruff format . && uv run ruff check .
uv run agent-registry gate \
  --manifest examples/claim-triage.manifest.yaml \
  --eval-result examples/claim-triage.eval.json
```

DB olmadan testler koşmaz — `conftest.py` şemayı uygular ve tabloları truncate eder.

## Durum (2026-11-29 — v0.4 hardening)

M0–M8 tamam. Yol haritaları: `docs/plans/2026-11-29-feature-roadmap.md` (v0.3) ve
`docs/plans/2026-11-29-hardening-roadmap.md` (v0.4).

```
308 test geçiyor · %91 kapsam · ruff + mypy temiz · CI yeşil (kapsam eşiği %90)
güvenlik: runtime manifest kimlik bağlama · audit TRUNCATE/immutability · webhook Fernet
üretim: migration defteri · /readyz · Docker+compose · gövde/hız sınırı · request-id/OTel
runtime: Ed25519 grant + JWKS + keys CLI · admission webhook + Helm · canary/fallback · TS SDK
yönetişim: deny_models · kritiklik→onay sayısı · onay süresi · audit cursor/export · report
kalite: Hypothesis · k6 · OpenAPI snapshot · %90 kapsam eşiği
borç: api/store paketleri · mypy/tsc · Docker build, gerçek webhook alıcısı,
      JWKS e2e, k6 CI job'u ve OTel extra'sı doğrulandı
```

## Sıradaki işler

- **Gerçek IdP ile OIDC e2e** — JWKS önbellek/anahtar rotasyonu ve claim eşlemesi saha testi.
- **Anahtar yönetimi CLI** — `agent-registry keys` ile kid üret/rotate; eski anahtarı emekliye ayır.
- **Sidecar resolver** — admission tamam; uygulama kodu değişmeden localhost resolve/grant.
- **Webhook alıcı örneği** — imza doğrulayan küçük bir alıcı + kuyruk gözlemi.
- **Çok bölgeli HA** — registry replica/failover; `REGION_FALLBACK` tek başına yeterli değil.
- **Grafana panosunu canlıya bağlama** — alarm kuralları hazır; scrape + bildirim kanalı.

## Yapma

- SQLAlchemy/ORM ekleme.
- Eval **çalıştırma** altyapısı yazma — bu depo yalnız sonucu kaydeder.
- Prompt/artifact depolama ekleme.
- Yazma arayüzü ekleme; `/ui` salt-okunur kalır.
- Public API şeklini `PLAN.md` güncellenmeden değiştirme.
- Testleri "geçsin diye" zayıflatma; kırılan test ya koddaki hatayı ya da yanlış varsayımı gösterir.
