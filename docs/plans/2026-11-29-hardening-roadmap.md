# Hardening Roadmap — Security, Production, Enforcement, Governance

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** v0.3'te eklenen yetenekleri üretime ve platform zorlamasına hazırlamak: kalan
güvenlik boşluklarını kapatmak, operasyonel sertleştirme, araç tarafı grant denetimi,
yönetişim genişletmeleri ve kalite kapıları.

**Architecture:** Mevcut `api → service → store` korunur. Yeni SQL dosyaları idempotent;
`init_schema` artık bir migration defteri tutar. Yeni uçlar rol + tenant kontrolünden geçer;
`/healthz`, `/readyz`, `/ui` veri içermeyen/auth'suz istisnalardır.

**Tech Stack:** Python 3.12, FastAPI, psycopg3, Pydantic v2, pytest, ruff, Postgres 16,
`cryptography` (webhook sırları), `hypothesis` (property testleri), Node 22 (TS SDK testleri).

---

## A. Güvenlik boşlukları

### A1 — Runtime manifest kimlik bağlama
- `runtime._verify`: `manifest.agent/tenant/version` zarftaki alanlarla eşleşmeli.
- Test: zarf `agent-a`, manifest `agent-b` → red; tenant/version uyuşmazlığı → red.

### A2 — `audit_event` TRUNCATE koruması
- `BEFORE TRUNCATE` statement trigger; yalnız `registry.maintenance = 'on'` iken izin.
- `conftest._clean` truncate öncesi `SET LOCAL registry.maintenance = 'on'`.
- Test: varsayılan TRUNCATE reddedilir; maintenance modunda çalışır.

### A3 — Sürüm satırı immutability
- Trigger `agent_id`, `semver`, `git_commit`, `created_by`, `created_at` değişimini reddeder.
- Test: `UPDATE agent_version SET semver=...` hata; state geçişleri hâlâ çalışır.

### A4 — Webhook sırlarının şifrelenmesi
- `crypto.py` (Fernet), `REGISTRY_WEBHOOK_KEY`; `secret_enc` kolonu.
- Teslimat `enc:v1:` önekini çözer; eski düz metin uyumluluğu korunur.
- Test: DB'de düz sır yok; roundtrip; yanlış anahtar reddedilir; anahtar yoksa webhook yazımı 503.

### A5 — Katalog rol/tenant denetimi
- GET uçlarına `publisher|security`; impact sorgusuna tenant filtresi.
- Test: runtime okuyamaz; başka kiracının etkisi görünmez.

### A6 — Grant audience + araç tarafı kapsam kontrolü
- Grant gövdesine `audience` (manifest tools); `verify_grant(..., audience=...)`,
  `require_scopes(grant, scopes)`.
- Test: yanlış audience red; eksik kapsam red; doğru kapsam geçer.

---

## B. Üretim sertleştirme

### B1 — Migration defteri
- `db.init_schema`: `schema_migration(filename PK, checksum, applied_at)`; dosya değişmedikçe
  yeniden uygulanmaz.
- Test: ikinci `init_schema()` hata vermez, tüm dosyalar kayıtlı.

### B2 — `/readyz`
- DB `SELECT 1`; 200/503; auth'suz (probe).
- Test: DB varken 200; `db.ping` hata verince 503.

### B3 — Uygulama Dockerfile + compose
- `Dockerfile`, compose `app` servisi (`db`'ye bağımlı, 8100).
- Test: dosya varlığı/parse (docker build bu makinede çalışmıyor).

### B4 — Gövde boyutu + hız sınırı
- `MAX_BODY_BYTES` (varsayılan 1 MiB), `RATE_LIMIT_PER_MINUTE` (0 = kapalı);
  in-memory fixed window, `429`/`413`.
- Test: büyük gövde 413; limit aşımı 429.

### B5 — Request ID + yapılandırılmış log (+ opsiyonel OTel)
- `X-Request-ID` üret/echo; JSON access log. OTel `[otel]` extra'sı varsa kurulur.
- Test: header döner; log satırı JSON.

### B6 — Audit arşivi
- `agent-registry archive-audit --before <ISO> --out <file>`: JSONL dışa aktarır, silmez.
- Test: satırlar dosyada; DB'de kayıt kalır.

### B7 — Prometheus alarmları + Grafana panosu
- `ops/prometheus/alerts.yml`, `ops/grafana/dashboard.json`.
- Test: YAML/JSON parse; coverage/resolve alarmları var.

---

## C. Runtime zorlaması

### C1 — `POST /v1/grants/verify`
- Runtime rolü; token'ı doğrular, audience/kapsam döner. Anahtarı olmayan araçlar için.
- Test: geçerli token 200; bozuk/süresi geçmiş 401.

### C2 — Araç tarafı grant bağımlılığı
- `examples/grant_fastapi.py`: `require_scopes` dependency.
- Test: `require_scopes` eksik kapsamda 403 fırlatır.

### C3 — TypeScript SDK
- `sdk/typescript/`: resolve + grant doğrulama (HMAC); `npm test` (Node 22).
- Test: imza doğrulama ve bozulma reddi.

### C4 — Canary attestation
- `attest` aktif yoksa canary deployment'ı da eşler; region bazlı.
- Test: canary sürümü attest edilebilir.

### C5 — Bölgesel fallback
- `REGISTRY_REGION_FALLBACK=true` ise bölge deployment'ı yokken `default` denenir; varsayılan kapalı.
- Test: kapalıyken 404; açıkken default sürümü döner.

---

## D. Yönetişim

### D1 — Policy genişletme
- `deny_models`; `required_approvals_for_criticality` (global onay sayısını yükseltir).
- Test: yasak model red; kritik ajan için iki onay gerekir.

### D2 — Onay süresi
- `promotion.expires_at`; süresi geçen pending onaylanamaz; `expire-approvals` CLI reddeder.
- Test: süresi geçmiş onay 409; CLI sayısı.

### D3 — Audit cursor + zaman filtresi
- `GET /v1/audit?before_id=&since=&until=`; keyset pagination.
- Test: filtre ve cursor.

### D4 — Uyum dışa aktarımı
- `GET /v1/export/audit?tenant=&since=&until=` JSONL (security).
- Test: satır sayısı ve içerik.

### D5 — Rapor CLI
- `agent-registry report --tenant`: stale, orphan, coverage, blocked özeti (JSON).
- Test: anahtarlar ve sayılar.

---

## E. Kalite

### E1 — Hypothesis property testleri
- Kanonik JSON sıra bağımsızlığı, sign/verify roundtrip, grant tamper.
- Test: `hypothesis` ile.

### E2 — k6 yük betiği
- `ops/k6/resolve.js`; resolve yolunu sabit QPS ile döver.

### E3 — OpenAPI sözleşme testi
- `docs/openapi.json` snapshot; `test_openapi_snapshot` karşılaştırır.

### E4 — Kapsam eşiği
- CI `--cov-fail-under=90`.

---

## Doğrulama (her task sonunda)

```bash
uv run ruff format . && uv run ruff check .
uv run pytest -q
```

Commit: conventional, task başına bir commit, `Co-Authored-By` yok.
