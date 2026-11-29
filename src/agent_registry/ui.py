"""Salt-okunur envanter kabuğu.

Sunucu hiçbir veri gömmaz; sayfa kullanıcının girdiği API anahtarıyla aynı
kaynak üzerinden `/v1/agents` ve `/v1/audit` çağırır. Yazma ucu içermez.
"""

UI_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agent Registry</title>
<style>
  :root { color-scheme: light dark; font-family: system-ui, sans-serif; }
  body { margin: 0 auto; max-width: 960px; padding: 24px; line-height: 1.5; }
  h1 { font-size: 1.4rem; margin: 0 0 4px; }
  .hint { opacity: .7; margin: 0 0 20px; }
  fieldset { border: 1px solid #8884; border-radius: 8px; padding: 12px 16px; margin: 0 0 16px; }
  label { display: inline-block; margin-right: 16px; }
  input { font: inherit; padding: 4px 8px; }
  button { font: inherit; padding: 6px 14px; margin-right: 8px; cursor: pointer; }
  table { border-collapse: collapse; width: 100%; font-size: .92rem; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #8883; }
  th { font-weight: 600; }
  #status { min-height: 1.5em; opacity: .8; }
</style>
</head>
<body>
<h1>Agent Registry</h1>
<p class="hint">Read-only inventory. The API key stays in this tab; nothing is stored.</p>
<fieldset>
  <label>API key <input id="key" type="password" autocomplete="off" size="28"></label>
  <label>Tenant <input id="tenant" value="denizbank" size="14"></label>
</fieldset>
<button id="agents">Agents</button>
<button id="audit">Audit</button>
<p id="status"></p>
<div id="out"></div>
<script>
const byId = (id) => document.getElementById(id);
async function load(path) {
  const key = byId("key").value.trim();
  if (!key) { byId("status").textContent = "API key required"; return; }
  byId("status").textContent = "Loading…";
  try {
    const res = await fetch(path, { headers: { Authorization: "Bearer " + key } });
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || String(res.status));
    render(body);
    byId("status").textContent = "Loaded";
  } catch (err) {
    byId("out").replaceChildren();
    byId("status").textContent = "Error: " + err.message;
  }
}
function table(root, cols, rows) {
  const t = document.createElement("table");
  const head = t.insertRow();
  for (const c of cols) {
    const th = document.createElement("th");
    th.textContent = c;
    head.append(th);
  }
  for (const row of rows) {
    const tr = t.insertRow();
    for (const c of cols) {
      const td = tr.insertCell();
      td.textContent = row[c] ?? "";
    }
  }
  root.append(t);
}
function render(body) {
  const out = byId("out");
  out.replaceChildren();
  if (Array.isArray(body.agents)) {
    return table(out, ["name", "tenant", "owner_team", "active_version"], body.agents);
  }
  if (Array.isArray(body.events)) {
    return table(out, ["ts", "actor", "action", "object_type", "object_id"], body.events);
  }
  const pre = document.createElement("pre");
  pre.textContent = JSON.stringify(body, null, 2);
  out.append(pre);
}
byId("agents").onclick = () => {
  const tenant = byId("tenant").value.trim();
  const query = tenant ? "?tenant=" + encodeURIComponent(tenant) : "";
  load("/v1/agents" + query);
};
byId("audit").onclick = () => load("/v1/audit?limit=50");
</script>
</body>
</html>
"""
