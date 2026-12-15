/* Merkle yardımcıları — DOM'a dokunmaz, node ile test edilir (tests/test_ui_merkle.py).
   Sunucu düğümü: sha256("node:" + sol + "|" + sağ), hash'ler "sha256:" önekleriyle.
   Kaynak: src/agent_registry/transparency.py::_node — iki taraf aynı baytları üretmeli. */

function hexBytes(hash) {
  const clean = String(hash).replace(/^sha256:/, "");
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i += 1) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
}

async function sha256Hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return "sha256:" + [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function nodeHash(left, right) {
  return sha256Hex(`node:${left}|${right}`);
}

// Kanıt yolunu yapraktan köke katla — tarayıcıda, sunucuya sormadan.
async function foldToRoot(leafHash, proof) {
  let node = leafHash;
  for (const step of proof) {
    node = step.side === "left" ? await nodeHash(step.hash, node) : await nodeHash(node, step.hash);
  }
  return node;
}
