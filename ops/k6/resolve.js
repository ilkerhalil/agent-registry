// k6 load test for the signed resolve path.
//   k6 run ops/k6/resolve.js -e REGISTRY_URL=http://127.0.0.1:8100 \
//       -e REGISTRY_API_KEY=rt-1 -e REGISTRY_TENANT=denizbank -e REGISTRY_AGENT=claim-triage
import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 10,
  duration: "30s",
  thresholds: {
    http_req_failed: ["rate<0.01"],
    // Ölçülen sayı, iddia edilen sayı: 40 VU'da p95 400 ms (docs/performance.md).
    // Daha sıkı bir eşik CI runner'ının gürültüsünü ölçer, çözümleme süresini değil.
    http_req_duration: ["p(95)<400"],
  },
};

const BASE = __ENV.REGISTRY_URL || "http://127.0.0.1:8100";
const KEY = __ENV.REGISTRY_API_KEY || "rt-1";
const TENANT = __ENV.REGISTRY_TENANT || "denizbank";
const AGENT = __ENV.REGISTRY_AGENT || "claim-triage";

export default function () {
  const url = `${BASE}/v1/agents/${TENANT}/${AGENT}/resolve?env=prod`;
  const response = http.get(url, {
    headers: { Authorization: `Bearer ${KEY}` },
  });
  check(response, {
    "status is 200": (result) => result.status === 200,
    "response is signed": (result) => Boolean(result.json("signature")),
    "grant is present": (result) => Boolean(result.json("grant.token")),
  });
  sleep(0.1);
}
