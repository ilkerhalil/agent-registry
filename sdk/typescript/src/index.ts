/**
 * Minimal Agent Registry client.
 *
 * Verifies the signed resolve envelope locally: manifest hash, signature, expiry,
 * identity binding and the scope grant. No dependencies; Node 22+.
 */

import { createHash, createHmac, randomUUID, timingSafeEqual } from "node:crypto";

export interface Grant {
  token: string;
  scopes: string[];
  expires_at: string;
}

export interface GrantClaims {
  agent: string;
  tenant: string;
  version: string;
  env: string;
  scopes: string[];
  audience: string[];
  expires_at: string;
}

export interface ResolveEnvelope {
  agent: string;
  tenant: string;
  version: string;
  env: string;
  region?: string;
  manifest: Record<string, unknown>;
  manifest_hash: string;
  signature: string;
  expires_at: string;
  grant?: Grant;
}

export interface ResolvedAgent extends ResolveEnvelope {
  manifest: Record<string, unknown>;
}

export interface ExpectedIdentity {
  agent: string;
  tenant: string;
  env: string;
  region?: string;
}

function sha256Hex(value: string): string {
  return createHash("sha256").update(value, "utf8").digest("hex");
}

export function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJson(item)).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    const record = value as Record<string, unknown>;
    const keys = Object.keys(record)
      .filter((key) => record[key] !== undefined)
      .sort();
    return `{${keys
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

function stripNulls(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => stripNulls(item));
  }
  if (value !== null && typeof value === "object") {
    const record = value as Record<string, unknown>;
    const out: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(record)) {
      if (item !== null && item !== undefined) {
        out[key] = stripNulls(item);
      }
    }
    return out;
  }
  return value;
}

export function manifestHash(manifest: Record<string, unknown>): string {
  return `sha256:${sha256Hex(canonicalJson(stripNulls(manifest)))}`;
}

export function buildSignedPayload(input: {
  agent: string;
  tenant: string;
  version: string;
  env: string;
  manifestHash: string;
  expiresAt: string;
  region?: string;
}): string {
  const payload: Record<string, unknown> = {
    agent: input.agent,
    tenant: input.tenant,
    version: input.version,
    env: input.env,
    manifest_hash: input.manifestHash,
    expires_at: input.expiresAt,
  };
  if (input.region !== undefined) {
    payload.region = input.region;
  }
  return canonicalJson(payload);
}

function hmacHex(body: string, key: string): string {
  return createHmac("sha256", key).update(body, "utf8").digest("hex");
}

export function signBody(body: string, key: string, kid?: string): string {
  const prefix = kid ? `hmac-sha256:${kid}:` : "hmac-sha256:";
  return prefix + hmacHex(body, key);
}

export function verifySignature(body: string, signature: string, key: string): void {
  if (!signature.startsWith("hmac-sha256:")) {
    throw new Error("signature format is invalid");
  }
  const rest = signature.slice("hmac-sha256:".length);
  const digest = rest.includes(":") ? rest.split(":", 2)[1] : rest;
  const expected = hmacHex(body, key);
  const left = Buffer.from(expected, "hex");
  const right = Buffer.from(digest, "hex");
  if (left.length !== right.length || !timingSafeEqual(left, right)) {
    throw new Error("signature does not match the payload");
  }
}

export function issueGrant(input: {
  agent: string;
  tenant: string;
  version: string;
  env: string;
  scopes: string[];
  audience: string[];
  expiresAt: string;
  key: string;
  kid?: string;
}): Grant {
  const scopes = [...input.scopes].sort();
  const audience = [...input.audience].sort();
  const body = canonicalJson({
    agent: input.agent,
    tenant: input.tenant,
    version: input.version,
    env: input.env,
    scopes,
    audience,
    expires_at: input.expiresAt,
  });
  const signature = signBody(body, input.key, input.kid);
  return {
    token: Buffer.from(body, "utf8").toString("base64") + "." + signature,
    scopes,
    expires_at: input.expiresAt,
  };
}

export function verifyGrant(token: string, key: string, audience?: string): GrantClaims {
  const dot = token.lastIndexOf(".");
  if (dot <= 0) {
    throw new Error("grant token is malformed");
  }
  const body = Buffer.from(token.slice(0, dot), "base64").toString("utf8");
  const signature = token.slice(dot + 1);
  let claims: GrantClaims;
  try {
    claims = JSON.parse(body) as GrantClaims;
  } catch (error) {
    throw new Error(`grant token is malformed: ${String(error)}`);
  }
  verifySignature(body, signature, key);
  if (new Date(claims.expires_at).getTime() <= Date.now()) {
    throw new Error("grant has expired");
  }
  if (audience !== undefined) {
    const allowed = claims.audience ?? [];
    if (!allowed.includes("*") && !allowed.includes(audience)) {
      throw new Error(`grant is not valid for audience ${audience}`);
    }
  }
  return claims;
}

function sameSet(left: string[] = [], right: string[] = []): boolean {
  const a = [...left].sort();
  const b = [...right].sort();
  return a.length === b.length && a.every((value, index) => value === b[index]);
}

export function verifyEnvelope(
  envelope: ResolveEnvelope,
  key: string,
  expected: ExpectedIdentity,
): ResolvedAgent {
  if (
    envelope.agent !== expected.agent ||
    envelope.env !== expected.env ||
    envelope.tenant !== expected.tenant ||
    (envelope.region ?? "default") !== (expected.region ?? "default")
  ) {
    throw new Error("resolve response does not match the requested identity");
  }
  if (manifestHash(envelope.manifest) !== envelope.manifest_hash) {
    throw new Error("manifest hash does not match the hash in the response");
  }
  const manifest = envelope.manifest as {
    agent?: string;
    tenant?: string;
    version?: string;
    tools?: string[];
    data_scopes?: string[];
  };
  if (
    manifest.agent !== envelope.agent ||
    manifest.tenant !== envelope.tenant ||
    manifest.version !== envelope.version
  ) {
    throw new Error("manifest identity does not match the resolve response");
  }
  const body = buildSignedPayload({
    agent: envelope.agent,
    tenant: envelope.tenant,
    version: envelope.version,
    env: envelope.env,
    manifestHash: envelope.manifest_hash,
    expiresAt: envelope.expires_at,
    region: envelope.region,
  });
  verifySignature(body, envelope.signature, key);
  if (new Date(envelope.expires_at).getTime() <= Date.now()) {
    throw new Error("manifest has expired");
  }
  if (envelope.grant) {
    const claims = verifyGrant(envelope.grant.token, key);
    if (
      claims.agent !== envelope.agent ||
      claims.tenant !== envelope.tenant ||
      claims.version !== envelope.version ||
      claims.env !== envelope.env
    ) {
      throw new Error("grant does not match the resolved manifest");
    }
    if (!sameSet(claims.scopes, manifest.data_scopes ?? [])) {
      throw new Error("grant scopes do not match the manifest");
    }
    if (!sameSet(claims.audience, manifest.tools ?? [])) {
      throw new Error("grant audience does not match the manifest tools");
    }
  }
  return { ...envelope, manifest: envelope.manifest };
}

export class AgentRegistryClient {
  private readonly baseUrl: string;
  private readonly apiKey: string;
  private readonly signingKey: string;
  readonly tenant: string;
  readonly region: string;

  constructor(options: {
    baseUrl: string;
    apiKey: string;
    signingKey: string;
    tenant: string;
    region?: string;
  }) {
    this.baseUrl = options.baseUrl.replace(/\/$/, "");
    this.apiKey = options.apiKey;
    this.signingKey = options.signingKey;
    this.tenant = options.tenant;
    this.region = options.region ?? "default";
  }

  async resolve(
    name: string,
    options: { env?: string; region?: string; routingKey?: string } = {},
  ): Promise<ResolvedAgent> {
    const env = options.env ?? "prod";
    const region = options.region ?? this.region;
    const query = new URLSearchParams({ env, region });
    if (options.routingKey) {
      query.set("routing_key", options.routingKey);
    }
    const url = `${this.baseUrl}/v1/agents/${encodeURIComponent(this.tenant)}/${encodeURIComponent(
      name,
    )}/resolve?${query.toString()}`;
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${this.apiKey}` },
    });
    if (!response.ok) {
      throw new Error(`registry ${response.status}: ${await response.text()}`);
    }
    const envelope = (await response.json()) as ResolveEnvelope;
    return verifyEnvelope(envelope, this.signingKey, {
      agent: name,
      tenant: this.tenant,
      env,
      region,
    });
  }

  async attest(agent: ResolvedAgent, runId: string = randomUUID()): Promise<unknown> {
    const url = `${this.baseUrl}/v1/agents/${encodeURIComponent(this.tenant)}/${encodeURIComponent(
      agent.agent,
    )}/attest`;
    const response = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${this.apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        version: agent.version,
        manifest_hash: agent.manifest_hash,
        env: agent.env,
        region: agent.region ?? "default",
        run_id: runId,
      }),
    });
    if (!response.ok) {
      throw new Error(`registry ${response.status}: ${await response.text()}`);
    }
    return response.json();
  }
}
