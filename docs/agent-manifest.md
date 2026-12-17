# Agent Manifest v0.2 çıktısı

Registry bir sürümü onayladığında, o kararın **dışarıdan doğrulanabilir** bir kaydı olmuyordu: grant
imzalıydı ama yalnızca çalışan ajanın elinde yaşıyordu. `GET …/agent-manifest` bu boşluğu
[Agent Manifest v0.2](https://manifest.agentrust-io.com/spec/agent-manifest-v0.2/) biçiminde
kapatıyor: onaylanmış sürüm, COSE_Sign1 zarfı içinde Ed25519 ile imzalanır ve standart sahibinin
kendi aracıyla doğrulanabilir.

```bash
docket keygen --out ~/.docket/agent-manifest.key      # 0600, git'e girmez
export AGENT_MANIFEST_KEY=~/.docket/agent-manifest.key

docket export-manifest --tenant denizbank --agent claim-triage --version 2.3.1 -o m.cose
manifest verify m.cose --public-key public.hex         # agent-manifest CLI
docket verify-manifest m.cose --public-key <b64url|hex>
```

```http
GET /v1/agents/{tenant}/{name}/versions/{semver}/agent-manifest?env=prod
Accept: application/cose        → imzalı zarf (COSE_Sign1, tag 18)
Accept: application/json        → {manifest, manifest_id, manifest_hash, cose_b64, …}
```

## Ne bağlanıyor, ne bağlanmıyor

`profile: "composition-only"` — spec'in "bir kapı ya da katalog, gelecekteki bir ajanın
bileşimini bilir" diye tanımladığı profil. Doğrulayıcı `INCOMPLETE` döner; **imza yine geçerlidir**.

| Yüzey | Durum | Neden |
|---|---|---|
| `policy_bundle` | bağlı | İhraç edilen Cedar metninin özeti; `policy_hash` ile aynı değer |
| `tool_manifest` | `unbound` | Registry şemayı, açıklamayı ve sunucu adını bilir; spec'in zorunlu tuttuğu `version`, `permission_scope`, `egress_destinations` alanlarını **kaydetmez**. Doldurup bilinmeyeni "yok" gibi yazmak uydurma alan olurdu |
| `system_prompt`, `model_identity`, `rag_corpus`, `memory_baseline`, `decision_trace`, `delegation_chain`, `supply_chain`, `hitl_record` | `unbound_artifacts` | Registry bunları görmez |

Sürüm yürürlükte değilse ihraç **409** (`version_not_in_force`): imzalı bir belge, grant'ı öldükten
sonra da "geçerli" diye okunur — bunu engellemek için imza atılmıyor, hata veriliyor.

Anahtar yoksa uç **503** döner ve çalıştırılacak komutu söyler (`docket keygen`). Kendi kendine
anahtar üretmek, imzayı anlamsız kılardı: her ihraçta değişen bir anahtar hiçbir şeyi bağlamaz.

## Neden referans uygulama

İmza COSE_Sign1 + Ed25519 + JCS (RFC 8785) istiyor. Bunu kendi başımıza yazmak, standardın
doğrulayıcısıyla uyuşmayan bir zarf üretme riski demekti. `agent-manifest` (Apache-2.0) opsiyonel
bağımlılık olarak kullanılıyor (`pip install 'docket-server[agentmanifest]'`); ürettiğimiz dosyayı
onların `manifest verify` komutu doğruluyor ve bu CI'da her push'ta koşuyor.

## Sınır

Bu bir **beyan** katmanı: "ne onaylandı" sorusunu cevaplar, "çalışırken ne oldu" sorusunu değil.
İkincisi grant + attestation tarafında; spec de bunu açıkça ayrı tutuyor. Yani bu uç, docket'in
mevcut zincirinin yerine geçmiyor — dışarıya verilebilen ucunu standart biçime taşıyor.

## AgentCore hedefi (aynı bilgi, başka gateway)

```http
GET …/versions/2.3.1/policy?format=cedar&target=agentcore&gateway_arn=arn:aws:bedrock-agentcore:…
```

`AgentCore::Action::"<Target>___<tool>"` ve `AgentCore::Gateway::"<arn>"` biçiminde politika üretir;
`principal` serbesttir çünkü AgentCore çağıranı JWT yetkilendiricisiyle doğrular. Kapsam koşulu
yazılmaz: kapsam terfi anında kapıda doğrulanmış bir olgudur, gateway'de yeniden uydurulmaz.

İki hedefin de kararı `cedar authorize` ile test edilir (`tests/test_policy_semantics.py`); metnin
şekli değil, verdiği karar doğrulanır.
