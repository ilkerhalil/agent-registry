# Feature Roadmap — Runtime Authority, Auth, Ops, Governance

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Registry'yi "katalog" olmaktan çıkarıp çalışma zamanının gerçek otoritesi yapmak:
kapsam bazlı kısa ömürlü kimlik bilgisi, run attestation, anahtar rotasyonu, OIDC,
rollback, bölge/canary, policy-as-code, dört göz onayı, kiracı katalogları, webhook ve
salt-okunur envanter.

**Architecture:** Mevcut katman korunur (`api → service → store`). Her yeni uç rol + tenant
kontrolünden geçer; audit append-only kalır; manifest satırı değişmez; kapı fail-closed
çalışır. Yeni SQL dosyaları `sql/00N_*.sql` olarak idempotent eklenir.

**Tech Stack:** Python 3.12, FastAPI, psycopg3, Pydantic v2, pytest, ruff, Postgres 16.
Yeni bağımlılık yalnız OIDC için `pyjwt` (opsiyonel `[crypto]`).

**Invariant değişiklikleri (PLAN.md güncellenecek):**
- Deployment tekilliği `(agent, env)` → `(agent, env, region)`.
- `promote` birden çok onay gerektirebilir (`PROMOTION_REQUIRED_APPROVALS`).
- Resolve yanıtı `grant` (kapsam + son kullanma) taşır.

**Kapsam dışı (değişmedi):** eval çalıştırma, prompt/artifact depolama, ORM, elle registry yazma.

---

## Faz 0 — Zemin

### Task 0.1: `service.py` pakete böl (500 satır kuralı)

**Files:** `src/agent_registry/service.py` → `src/agent_registry/service/{__init__,common,registry,lifecycle,resolve,catalogs}.py`

- `common.py`: `RegistryError`, `_require_version`, `_artifact_store`, `_baseline_eval`.
- `registry.py`: `register_agent`, `create_version`, `validate_version`, `_check_eval_gates`.
- `lifecycle.py`: `promote_version`, `transition`, `retire_agent`, `rollback_version`.
- `resolve.py`: `resolve`, `attest`, `build_signed_payload`.
- `catalogs.py`: `load_catalog_data`, `_evaluate_gate`, `_gate_payload`.
- `__init__.py`: public isimleri re-export eder (mevcut import'lar kırılmaz).

**Doğrulama:** `pytest` 134 test yeşil; `ruff check` temiz; hiçbir dosya > 500 satır.

---

## Faz 1 — Hızlı ve bağımsız kazanımlar

### Task 1.1: Anahtar rotasyonu (`kid` + çoklu anahtar)

**Files:** `signing.py`, `signers.py`, `config.py`, `runtime.py`, `sql/*` (yok), tests.

- İmza biçimi geriye uyumlu: eski `hmac-sha256:<hex>`; yeni `hmac-sha256:<kid>:<hex>`.
- `Settings`: `registry_signing_key_id` (aktif kid), `registry_signing_keys` (JSON `{kid: key}`).
- `HmacSigner(key, kid, verify_keys)`: imzalar aktif kid ile; doğrulamada kid'i çözer,
  yoksa tüm anahtarları dener. Bilinmeyen kid fail-closed.
- `get_signer`: tekil `REGISTRY_SIGNING_KEY`'i aktif kid altına yerleştirir (uyumluluk).
- `AgentRuntime(signing_keys={kid: key}, key_id=...)` ile dönen imzaları doğrular.
- **Testler:** eski imza doğrulanır; k1 ile imzalanan yük k2 aktifken de doğrulanır;
  bilinmeyen kid reddedilir; runtime rotasyondan sonra da çalışır.

### Task 1.2: Resolve audit + run attestation + kapsama metriği

**Files:** `sql/004_runtime.sql`, `store.py`, `service/resolve.py`, `api.py`,
`runtime.py`, `tests/test_attestation.py`, `tests/test_metrics.py`.

- `runtime_attestation` tablosu: `run_id UNIQUE`, agent/version/env/region, hash, reported_by.
- `POST /v1/agents/{tenant}/{name}/attest` (runtime rolü): aktif deployment ile
  version/hash eşleşmezse 409 (`attestation_mismatch`); `run_id` tekrarı idempotent.
- `resolve` her çağrıda `version.resolve` audit'i yazar (actor, env, version).
- SDK: `AgentRuntime.attest(resolved, run_id=...)`.
- `/metrics`: `resolves_total{tenant,env}`, `attestations_total{tenant,env}`,
  `runtime_coverage_ratio{tenant,env}` (son 24 saatte attest edilen aktif deployment oranı).
- **Testler:** eşleşen attest kabul; bozuk hash/version red; tenant izolasyonu; tekrar
  idempotent; resolve audit'i; metrik satırları.

### Task 1.3: `:rollback`

**Files:** `service/lifecycle.py`, `store.py`, `api.py`, `tests/test_rollback.py`.

- Hedef sürümün manifestinden **yeni sürüm** üret (patch bump), eval sonucunu/artefaktını kopyala,
  `validated` yap, normal kapıyla `prod`'a terfi et. Eski sürüm `deprecated` kalır; `retired`
  geri dönmez kuralı korunur.
- `POST /v1/agents/{tenant}/{name}/versions/{semver}:rollback` (publisher + tenant).
- Audit: `version.rollback` (target → new).
- **Testler:** terfi sonrası rollback yeni semver üretir, aktif onu gösterir, hedef deprecated
  kalır; bilinmeyen sürüm 404; aktif sürüme rollback 409; audit kaydı.

### Task 1.4: Ajan emekliliği + artefakt GC

**Files:** `service/lifecycle.py`, `store.py`, `api.py`, `cli.py`, `tests/test_retirement.py`.

- `POST /v1/agents/{tenant}/{name}:retire` (publisher): `agent.retired_at`, tüm deployment'lar
  kapanır, audit `agent.retire`. Emekli ajana yeni sürüm/terfi/resolve yok (mevcut kontroller).
- `agent-registry gc-artifacts --dry-run`: hiçbir `agent_version.eval_artifact` tarafından
  referans edilmeyen artefaktları siler; audit'e dokunmaz.
- **Testler:** retire sonrası create/promote/resolve reddi; GC yalnız sahipsiz dosyayı siler.

### Task 1.5: Eval kanıtı ucu + artefakt geri okuma

**Files:** `service/common.py`, `service/lifecycle.py`, `api.py`, `tests/test_eval_evidence.py`.

- `promote` öncesi `eval_artifact` varsa oku, içerik hash'ini doğrula ve saklanan
  `eval_result` ile karşılaştır; uyuşmazsa kapı düşer (`eval_artifact_mismatch`).
- `GET /v1/agents/{tenant}/{name}/versions/{semver}/eval` (publisher/security): özet + artefakt anahtarı.
- **Testler:** artefakt bozulursa terfi 409; uç doğru tenant'ta 200, başka tenant'ta 404.

### Task 1.6: Envanter filtreleri + sayfalama

**Files:** `store.py`, `api.py`, `tests/test_api.py`.

- `GET /v1/agents?tenant=&owner=&stale=&limit=&offset=`: `stale=true` → aktif sürüm 90 günden
  eski; `limit` 1–500; yanıt `{agents, total}`.
- **Testler:** stale filtresi, limit/offset, tenant zorunluluğu korunur.

---

## Faz 2 — Kimlik, kapsam, kiracılık

### Task 2.1: Kapsam bazlı kısa ömürlü grant

**Files:** `grants.py`, `service/resolve.py`, `runtime.py`, `config.py`, `tests/test_grants.py`.

- `resolve` yanıtına `grant`: `{token, scopes, expires_at}`; token aynı imza backend'iyle
  imzalanır, gövde `{agent,tenant,version,env,scopes,expires_at}`.
- `verify_grant(token, signer)`; SDK `agent.grant` / `agent.scopes`.
- `RESOLVE_GRANT_TTL_SECONDS` (varsayılan 60).
- **Testler:** grant doğrulanır, kapsamları taşır, süresi geçince reddedilir, bozulursa reddedilir.

### Task 2.2: OIDC backend (+ proxy mTLS)

**Files:** `auth.py`, `config.py`, `pyproject.toml`, `tests/test_oidc.py`.

- `REGISTRY_OIDC_ISSUER`, `AUDIENCE`, `JWKS_URL` veya `HS256_SECRET`; claim eşlemesi
  `sub → actor`, `roles`, `tenants`. API anahtarı yoksa OIDC denenir; ikisi de yoksa fail-closed.
- Proxy mTLS: `REGISTRY_TRUST_CLIENT_CERT_HEADER=true` iken `X-Client-Cert-Subject`'ten
  `Principal` üretir; yalnız güvenilen TLS sonlandırıcı arkasında kullanılır (README'de uyarı).
- **Testler:** geçerli/expired/wrong-audience token; rol/tenant eşlemesi; header modu kapalıyken red.

### Task 2.3: Kiracı kapsamlı kataloglar

**Files:** `sql/005_tenant_catalog.sql`, `store.py`, `service/catalogs.py`, `api.py`,
`tests/test_catalogs.py`.

- `tool_catalog`/`model_catalog`/`team_catalog` PK `(tenant, name)`; `tenant='*'` global.
- Katalog okuması kiracıya özel + global birleşimi; yazma yalnız kendi kiracısına.
- **Testler:** kiracıya özel araç yalnız o kiracıda görünür; global fallback; başka kiracıya yazma 403.

### Task 2.4: Policy-as-code

**Files:** `sql/006_policy.sql`, `policy.py`, `service/catalogs.py`, `api.py`, `tests/test_policy.py`.

- `policy(name, tenant, version, rules JSONB, hash, active)`; kurallar: `require_human_gate_for_criticality`,
  `max_budget_usd_per_task`, `deny_tools`, `require_attestation`.
- Kapı aktif politikayı okur, ihlalde yeni `policy` kontrolü düşer; `policy_hash` promotion'a yazılır.
- **Testler:** kritik ajan human_gate'siz red; bütçe aşımı red; hash kaydı; tenant izolasyonu.

### Task 2.5: Dört göz onayı

**Files:** `sql/007_approval.sql`, `service/lifecycle.py`, `api.py`, `tests/test_approvals.py`.

- `PROMOTION_REQUIRED_APPROVALS` (varsayılan 1 = mevcut davranış). >1 ise `promote` `pending`
  kaydı döner; farklı aktörler `POST /v1/promotions/{id}:approve` ile onaylar; yeterli sayıda
  onayda terfi tek transaction'da yürür. Kendi talebini onaylama yasak.
- **Testler:** tek onayla pending; iki farklı aktörle tamamlanır; aynı aktör ikinci onay veremez.

---

## Faz 3 — Çalışma zamanı genişletmeleri

### Task 3.1: Bölge bazlı resolve + canary

**Files:** `sql/008_region_canary.sql`, `store.py`, `service/resolve.py`, `api.py`,
`runtime.py`, `tests/test_regions.py`.

- Deployment tekilliği `(agent, env, region)`; `resolve(..., region=)` ve SDK `region`.
- `status='canary'` deployment + `canary_weight`; `routing_key` verilirse deterministik
  hash ile canary/aktif seçilir; verilmezse aktif.
- **Testler:** bölgeler bağımsız; canary ağırlığı 0/100; routing_key deterministik.

### Task 3.2: Lifecycle webhook / outbox

**Files:** `sql/009_webhook.sql`, `webhooks.py`, `store.py`, `cli.py`, `tests/test_webhooks.py`.

- `webhook(url, secret, events, tenant)` + `webhook_delivery` outbox; audit olayları outbox'a yazılır.
- `agent-registry deliver-webhooks --once`: imzalı (HMAC) POST, başarısızlıkta retry/backoff.
- **Testler:** olay outbox'a düşer; imza doğrulanır; başarısız teslim retry'a girer.

### Task 3.3: Salt-okunur envanter UI

**Files:** `ui.py`, `api.py`, `tests/test_ui.py`.

- `/ui` tek sayfa HTML: API anahtarını tarayıcıda sorar, `/v1/agents` ve `/v1/audit`'i çağırır.
  Sunucu tarafı oturum/secret yok; yazma yok.
- **Testler:** `/ui` 200 döner; HTML içinde yazma ucu yok; auth'suz API çağrısı yapmaz.

---

## Doğrulama (her task sonunda)

```bash
uv run ruff format . && uv run ruff check .
uv run pytest -q
```

Commit kuralı: conventional commit, task başına bir commit, `Co-Authored-By` yok.
