/* docket UI — plain browser JS, no build step, no dependencies.
 *
 * Everything here talks to the API that served the page, with the key the user pasted.
 * Renderers build DOM nodes and set textContent, never innerHTML, so registry data cannot
 * become markup.
 */

const state = {
  key: sessionStorage.getItem("docket.key") || "",
  tenant: sessionStorage.getItem("docket.tenant") || "",
  theme: sessionStorage.getItem("docket.theme") || "dark",
};

const $ = (sel, root = document) => root.querySelector(sel);

/* ---------- tiny DOM helpers ---------- */

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function fmtTime(value) {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit",
  });
}

function fmtUsd(value) {
  if (value === null || value === undefined) return "—";
  if (value === 0) return "$0";
  if (value < 0.01) return "$" + value.toFixed(6);
  return "$" + value.toFixed(2);
}

function shortHash(hash) {
  if (!hash) return "—";
  const [algo, digest] = String(hash).split(":");
  return algo && digest ? `${algo}:${digest.slice(0, 10)}…` : String(hash);
}

function chip(text, cls = "") {
  return el("span", { class: `chip ${cls}`.trim(), text });
}

/* ---------- status + errors ---------- */

let statusTimer = null;
function toast(message) {
  const node = $("#status");
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => node.classList.remove("show"), 2200);
}

function errorCard(err) {
  const detail = err.detail
    ? el("pre", {
        class: "mono",
        style: "margin:8px 0 0; white-space:pre-wrap; color:var(--muted)",
        text: JSON.stringify(err.detail, null, 2),
      })
    : null;
  return el(
    "div",
    { class: "error" },
    el("strong", { class: "code", text: `${err.status || ""} ${err.error || "error"}`.trim() }),
    el("div", { style: "margin-top:4px", text: err.message || err.error || String(err) }),
    err.decision_id
      ? el("div", { class: "note", style: "margin-top:8px" }, "decision ", el("code", { text: err.decision_id }),
          " — run ", el("code", { text: `docket explain ${err.decision_id}` }))
      : null,
    detail,
  );
}

/* ---------- API ---------- */

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      Authorization: `Bearer ${state.key}`,
      ...(options.body ? { "content-type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  const text = await response.text();
  let body = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = { error: "invalid_json", message: text.slice(0, 200) };
  }
  if (!response.ok) {
    const err = new Error(body?.message || body?.error || `HTTP ${response.status}`);
    Object.assign(err, { status: response.status, decision_id: body?.decision_id }, body || {});
    throw err;
  }
  return body;
}

const qs = (params) => {
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") search.set(k, v);
  }
  const s = search.toString();
  return s ? `?${s}` : "";
};

/* ---------- shell ---------- */

function setTheme(theme) {
  state.theme = theme;
  sessionStorage.setItem("docket.theme", theme);
  document.documentElement.dataset.theme = theme;
}

function markTabs(route) {
  for (const link of document.querySelectorAll("#tabs a")) {
    const target = link.getAttribute("href").replace("#/", "");
    if (route.startsWith(target)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

function fillTenantPicker(tenants, allowAll) {
  const picker = $("#tenantPick");
  const current = state.tenant;
  clear(picker);
  if (allowAll) picker.append(el("option", { value: "", text: "All tenants" }));
  for (const tenant of tenants) picker.append(el("option", { value: tenant, text: tenant }));
  if (current && !tenants.includes(current) && current !== "") {
    picker.append(el("option", { value: current, text: current }));
  }
  picker.value = current;
}

async function discoverTenants() {
  try {
    const body = await api("/v1/agents" + qs({ tenant: state.tenant || null, limit: 500 }));
    const tenants = [...new Set((body.agents || []).map((a) => a.tenant))].sort();
    fillTenantPicker(tenants.length ? tenants : [state.tenant].filter(Boolean), !state.tenant);
  } catch {
    /* the view will surface the real error */
  }
}

function showShell(connected) {
  $("#topbar").hidden = !connected;
  $("#gate").hidden = connected;
}

async function connect() {
  state.key = $("#keyInput").value.trim() || state.key;
  state.tenant = $("#tenantInput").value.trim() || state.tenant;
  if (!state.key) return;
  sessionStorage.setItem("docket.key", state.key);
  sessionStorage.setItem("docket.tenant", state.tenant);
  try {
    await api("/v1/agents" + qs({ tenant: state.tenant || null, limit: 1 }));
  } catch (err) {
    $("#gate").hidden = false;
    $("#topbar").hidden = true;
    const main = $("#main");
    const existing = $(".error", main);
    if (existing) existing.remove();
    main.prepend(errorCard(err));
    return;
  }
  showShell(true);
  await discoverTenants();
  if (!location.hash || location.hash === "#/") location.hash = "#/overview";
  else render();
}

/* ---------- overview ---------- */

async function viewOverview(main) {
  const tenant = state.tenant || null;
  main.append(el("h1", { text: "Overview" }));
  main.append(
    el("p", { class: "sub", text: tenant ? `Tenant ${tenant}` : "All tenants this key can read" }),
  );

  const results = await Promise.allSettled([
    api("/v1/agents" + qs({ tenant, limit: 200 })),
    api("/v1/frozen" + qs({ tenant })),
    tenant ? api("/v1/spend" + qs({ tenant })) : Promise.resolve(null),
    api("/v1/decisions" + qs({ tenant, limit: 100 })),
  ]);
  const [agentsRes, frozenRes, spendRes, decisionsRes] = results;
  if (agentsRes.status === "rejected") throw agentsRes.reason;

  const agents = agentsRes.value.agents || [];
  const frozen = frozenRes.status === "fulfilled" ? frozenRes.value.frozen || [] : [];
  const spend = spendRes.status === "fulfilled" ? spendRes.value : null;
  const refusals = decisionsRes.status === "fulfilled" ? decisionsRes.value.decisions || [] : [];

  const activeCount = agents.filter((a) => !a.retired_at).length;
  main.append(
    el("div", { class: "grid cols-4", style: "margin-bottom:18px" },
      statCard("Agents", String(agents.length), `${activeCount} active`),
      statCard("Frozen", String(frozen.length), frozen.length ? "resolve returns 423" : "nothing frozen", frozen.length > 0),
      statCard("Spend", spend ? fmtUsd(spend.total_usd) : "—",
        spend ? `${spend.runs} run(s)` : "needs a single tenant"),
      statCard("Refusals", String(refusals.length), "recorded in this tenant", refusals.length > 0),
    ),
  );

  const head = el("div", { class: "section-head" },
    el("h2", { text: "Agents" }),
    el("span", { class: "meta", text: `${agents.length} row(s)` }),
  );
  main.append(head);

  if (!agents.length) {
    main.append(el("div", { class: "card empty", text: "No agents in this tenant yet." }));
    return;
  }

  const search = el("input", {
    type: "search", placeholder: "Filter by name, owner…", "aria-label": "Filter agents",
    oninput: (event) => filterRows(table, event.target.value),
  });
  main.append(el("div", { class: "toolbar" }, search));

  const table = el("table");
  table.append(
    el("thead", {}, el("tr", {},
      el("th", { text: "Agent" }), el("th", { text: "Tenant" }), el("th", { text: "Owner" }),
      el("th", { text: "Active version" }), el("th", { text: "Since" }), el("th", { text: "State" }),
    )),
  );
  const body = el("tbody");
  for (const agent of agents) {
    const frozenRow = frozen.find((f) => f.tenant === agent.tenant && (f.name === agent.name || f.name === "*"));
    body.append(
      el("tr", {
        class: "clickable",
        onclick: () => { location.hash = `#/agents/${agent.tenant}/${agent.name}`; },
      },
        el("td", {}, el("a", { href: `#/agents/${agent.tenant}/${agent.name}`, text: agent.name })),
        el("td", { text: agent.tenant }),
        el("td", { text: agent.owner_team || "—" }),
        el("td", {}, el("code", { text: agent.active_version || "—" })),
        el("td", { text: fmtTime(agent.active_since) }),
        el("td", {},
          agent.retired_at ? chip("retired", "retired") : null,
          frozenRow ? chip(frozenRow.name === "*" ? "tenant frozen" : "frozen", "frozen") : null,
          !agent.retired_at && !frozenRow ? chip("running", "active") : null,
        ),
      ),
    );
  }
  table.append(body);
  main.append(el("div", { class: "table-wrap" }, table));
}

function statCard(k, v, sub, bad) {
  return el("div", { class: `card stat${bad ? " bad" : ""}` },
    el("div", { class: "k", text: k }),
    el("div", { class: "v", text: v, }, sub ? el("small", { text: " " + sub }) : null),
  );
}

function filterRows(table, needle) {
  const q = needle.trim().toLowerCase();
  for (const row of table.tBodies[0].rows) {
    row.hidden = q !== "" && !row.textContent.toLowerCase().includes(q);
  }
}

/* ---------- agent detail ---------- */

async function viewAgent(main, tenant, name) {
  const base = `/v1/agents/${encodeURIComponent(tenant)}/${encodeURIComponent(name)}`;
  const [detail, versions, deployments, promotions] = await Promise.all([
    api(base), api(`${base}/versions`), api(`${base}/deployments`), api(`${base}/promotions`),
  ]);

  main.append(el("div", { class: "crumb" },
    el("a", { href: "#/overview", text: "Overview" }), " / ", tenant, " / ", name));

  const frozen = detail.freeze?.frozen;
  main.append(
    el("div", { class: "agent-head" },
      el("div", {},
        el("h1", {}, name, " ", frozen ? chip(`frozen · ${detail.freeze.scope}`, "frozen") : chip("running", "active")),
        el("p", { class: "purpose", text: detail.agent.purpose || "No purpose recorded." }),
        el("div", { class: "badges", style: "margin-top:10px" },
          chip(`owner ${detail.agent.owner_team || "—"}`),
          detail.active.model ? chip(`model ${detail.active.model}`) : null,
          detail.active.criticality ? chip(`criticality ${detail.active.criticality}`) : null,
          detail.agent.retired_at ? chip("agent retired", "retired") : null,
        ),
      ),
      el("div", { class: "detail-actions" },
        frozen
          ? el("button", { class: "btn", onclick: () => unfreeze(tenant, name, detail.freeze.scope) }, "Unfreeze")
          : el("button", { class: "btn danger", onclick: () => freeze(tenant, name) }, "Freeze"),
      ),
    ),
  );

  if (frozen) {
    main.append(el("div", { class: "error", style: "margin-top:16px" },
      el("strong", { text: `${detail.freeze.scope} freeze is in effect` }),
      el("div", { style: "margin-top:4px", text: detail.freeze.reason || "(no reason given)" }),
      el("div", { class: "note", style: "margin-top:6px",
        text: `since ${fmtTime(detail.freeze.since)} by ${detail.freeze.by || "—"}` }),
    ));
  }

  main.append(
    el("div", { class: "grid cols-4", style: "margin:18px 0" },
      statCard("Active version", detail.active.semver || "—", shortHash(detail.active.manifest_hash)),
      statCard("Eval", detail.active.success_rate != null ? detail.active.success_rate.toFixed(3) : "—",
        "success rate"),
      statCard("Versions", String(detail.counts.versions), `${detail.counts.retired_versions} retired`),
      statCard("Deployments", String(detail.counts.deployments), "active env/region"),
    ),
  );

  main.append(el("h2", { text: "Scopes and tools" }));
  const scopes = detail.active.data_scopes || [];
  const tools = detail.active.tools || [];
  main.append(el("div", { class: "card" },
    el("div", { class: "badges", style: "margin-bottom:10px" },
      scopes.length ? scopes.map((s) => chip(typeof s === "string" ? s : JSON.stringify(s))) : chip("no scopes")),
    el("div", { class: "badges" },
      tools.length ? tools.map((t) => chip(typeof t === "string" ? t : t.name || JSON.stringify(t))) : chip("no tools")),
  ));

  main.append(el("h2", { text: "Versions" }));
  main.append(el("div", { class: "table-wrap" }, buildTable(
    ["Version", "State", "Hash", "Eval", "Created", "Commit"],
    versions.versions.map((v) => [
      el("code", { text: v.semver }),
      chip(v.state, v.state === "active" ? "active" : v.state === "retired" ? "retired" : ""),
      el("code", { title: v.manifest_hash || "", text: shortHash(v.manifest_hash) }),
      v.success_rate != null ? `${v.success_rate.toFixed(3)}${v.total_cases ? ` · ${v.total_cases} cases` : ""}` : "—",
      fmtTime(v.created_at),
      v.git_commit ? el("code", { text: v.git_commit.slice(0, 8) }) : "—",
    ]),
    "No versions yet.",
  )));

  main.append(el("h2", { text: "Deployments" }));
  main.append(el("div", { class: "table-wrap" }, buildTable(
    ["Env", "Region", "Version", "Status", "Deployed by", "At"],
    deployments.deployments.map((d) => [
      d.env, d.region, el("code", { text: d.semver }),
      chip(d.status, d.status === "active" ? "active" : d.status === "stopped" ? "stopped" : "rejected"),
      d.deployed_by, fmtTime(d.deployed_at),
    ]),
    "No deployments recorded.",
  )));

  main.append(el("h2", { text: "Promotions" }));
  main.append(el("div", { class: "table-wrap" }, buildTable(
    ["#", "Env", "Version", "Decision", "Approver", "Approvals", "Policy", "At"],
    promotions.promotions.map((p) => [
      el("code", { text: String(p.id) }),
      p.env, el("code", { text: p.semver }),
      chip(p.decision, p.decision === "approved" ? "active" : p.decision === "pending" ? "pending" : "rejected"),
      p.approver || "—",
      String(p.approvals ?? 0),
      p.policy_hash ? el("code", { title: p.policy_hash, text: shortHash(p.policy_hash) }) : "—",
      fmtTime(p.decided_at),
    ]),
    "No promotions yet.",
  )));
}

function buildTable(headers, rows, emptyText) {
  if (!rows.length) return el("div", { class: "empty", text: emptyText });
  const table = el("table");
  table.append(el("thead", {}, el("tr", {}, headers.map((h) => el("th", { text: h })))));
  const body = el("tbody");
  for (const row of rows) {
    // Bir satır ya hücre dizisidir ya da kendi kurulmuş <tr> (tıklama dinleyicisi olan).
    body.append(row instanceof Node ? row : el("tr", {}, row.map((cell) => el("td", {}, cell))));
  }
  table.append(body);
  return table;
}

/* ---------- freeze actions ---------- */

function reasonDialog() {
  let dialog = $("#reasonDialog");
  if (dialog) return dialog;
  dialog = el("dialog", { id: "reasonDialog", class: "card", style: "max-width:420px" });
  dialog.append(
    el("h2", { style: "margin-top:0", text: "Why is this being frozen?" }),
    el("p", { class: "sub", text: "The reason is stored, shown to operators and written to the audit trail." }),
    el("textarea", { id: "reasonText", rows: "3", style: "width:100%; font:inherit; padding:8px; border-radius:8px; border:1px solid var(--line); background:var(--panel-2); color:var(--text)", placeholder: "prompt injection in the wild" }),
    el("div", { style: "display:flex; gap:8px; justify-content:flex-end; margin-top:12px" },
      el("button", { class: "btn", onclick: () => dialog.close("cancel") }, "Cancel"),
      el("button", { class: "btn primary", onclick: () => dialog.close("ok") }, "Freeze"),
    ),
  );
  document.body.append(dialog);
  return dialog;
}

function askReason() {
  const dialog = reasonDialog();
  dialog.showModal();
  return new Promise((resolve) => {
    const done = () => {
      dialog.removeEventListener("close", done);
      resolve(dialog.returnValue);
    };
    dialog.addEventListener("close", done);
  });
}

async function freeze(tenant, name) {
  if ((await askReason()) !== "ok") return;
  const reason = $("#reasonText").value.trim();
  if (reason.length < 3) return toast("a reason is required (3+ characters)");
  try {
    await api(`/v1/agents/${encodeURIComponent(tenant)}/${encodeURIComponent(name)}:freeze`, {
      method: "POST", body: JSON.stringify({ reason }),
    });
    toast("frozen — resolve now returns 423");
    render();
  } catch (err) {
    toast(`refused: ${err.error || err.message}`);
    const main = $("#main");
    const existing = $(".error", main);
    if (existing) existing.remove();
    main.prepend(errorCard(err));
  }
}

async function unfreeze(tenant, name, scope) {
  if (scope === "tenant") {
    try {
      await api(`/v1/tenants/${encodeURIComponent(tenant)}:unfreeze`, { method: "POST" });
      toast("unfrozen");
      render();
    } catch (err) {
      toast(`refused: ${err.error || err.message}`);
    }
    return;
  }
  // İki aktör: sahip ekip ister, güvenlik onaylar.
  const base = `/v1/agents/${encodeURIComponent(tenant)}/${encodeURIComponent(name)}`;
  try {
    const request = await api(`${base}:request-unfreeze`, { method: "POST" });
    const id = request && request.request_id;
    if (!id) {
      toast("unfreeze request did not return an id");
      return;
    }
    if (
      request.reused &&
      window.confirm(
        `Request #${id} was opened by ${request.requested_by}. Approve it as security with this key?`,
      )
    ) {
      await api(`${base}:unfreeze?request_id=${encodeURIComponent(id)}`, { method: "POST" });
      toast("unfrozen");
      render();
      return;
    }
    toast(
      `request #${id} opened — a different security key must approve it ` +
        `(switch keys and press Unfreeze again, or: docket unfreeze ${tenant}/${name} --request-id ${id})`,
    );
  } catch (err) {
    toast(`refused: ${err.error || err.message}`);
  }
}

/* ---------- frozen ---------- */

async function viewFrozen(main) {
  main.append(el("h1", { text: "Frozen" }));
  main.append(el("p", { class: "sub", text: "New runs refuse with 423; running agents stop within the SDK cache TTL." }));
  const body = await api("/v1/frozen" + qs({ tenant: state.tenant || null }));
  main.append(el("div", { class: "table-wrap" }, buildTable(
    ["Scope", "Tenant", "Agent", "Reason", "Since", "By", "Action"],
    (body.frozen || []).map((row) => [
      chip(row.scope || (row.name === "*" ? "tenant" : "agent"), "frozen"),
      row.tenant, el("code", { text: row.name }),
      el("div", {
        style: "white-space:normal; min-width:180px; max-width:340px",
        text: row.reason || "—",
      }),
      fmtTime(row.ts || row.since), row.actor || row.by || "—",
      row.name === "*"
        ? el("button", { class: "btn", onclick: () => unfreeze(row.tenant, row.name, "tenant") }, "Unfreeze tenant")
        : el("button", { class: "btn", onclick: () => unfreeze(row.tenant, row.name, "agent") }, "Unfreeze"),
    ]),
    "Nothing is frozen.",
  )));
}

/* ---------- refusals ---------- */

async function viewDecisions(main) {
  main.append(el("h1", { text: "Refusals" }));
  main.append(el("p", { class: "sub", text: "Every 4xx is stored with a decision id; click a row to see why." }));
  const body = await api("/v1/decisions" + qs({ tenant: state.tenant || null, limit: 100 }));
  const panel = el("div", { style: "margin-top:16px" });
  const rows = body.decisions || [];

  main.append(el("div", { class: "table-wrap" }, buildTable(
    ["When", "Status", "Code", "Actor", "Tenant", "Request"],
    rows.map((d) => {
      const tr = el("tr", { class: "clickable" },
        el("td", { text: fmtTime(d.ts) }),
        el("td", {}, chip(String(d.status), d.status >= 500 ? "rejected" : "pending")),
        el("td", {}, el("code", { text: d.code })),
        el("td", { text: d.actor || "—" }),
        el("td", { text: d.tenant || "—" }),
        el("td", { class: "mono", style: "white-space:normal; min-width:260px", text: `${d.method} ${d.path}` }),
      );
      tr.addEventListener("click", async () => {
        clear(panel);
        try {
          const decision = await api(`/v1/decisions/${encodeURIComponent(d.id)}`);
          panel.append(decisionCard(decision));
        } catch (err) {
          panel.append(errorCard(err));
        }
      });
      return tr;
    }),
    "No refusals recorded for this tenant.",
  )));
  main.append(panel);
}

function decisionCard(d) {
  const detail = d.detail
    ? el("pre", { class: "mono", style: "white-space:pre-wrap; margin:8px 0 0; color:var(--muted)", text: JSON.stringify(d.detail, null, 2) })
    : null;
  return el("div", { class: "card" },
    el("div", { class: "section-head" },
      el("strong", { text: `${d.status} ${d.code}` }),
      el("span", { class: "meta mono", text: d.id }),
    ),
    el("dl", { class: "kv", style: "margin-top:12px" },
      el("dt", { text: "When" }), el("dd", { text: fmtTime(d.ts) }),
      el("dt", { text: "Actor" }), el("dd", { text: d.actor || "—" }),
      el("dt", { text: "Tenant" }), el("dd", { text: d.tenant || "—" }),
      el("dt", { text: "Request" }), el("dd", { class: "mono", text: `${d.method} ${d.path}` }),
      el("dt", { text: "Request id" }), el("dd", { class: "mono", text: d.request_id || "—" }),
      el("dt", { text: "Message" }), el("dd", { text: d.message || "—" }),
    ),
    detail,
  );
}

/* ---------- audit ---------- */

async function viewAudit(main) {
  main.append(el("h1", { text: "Audit" }));
  main.append(el("p", { class: "sub", text: "Append-only events. Reading them needs a security key." }));
  const filters = { tenant: null, object_type: "", object_id: "", limit: 100 };
  const typeInput = el("input", { placeholder: "object_type (agent, version…)", value: "" });
  const idInput = el("input", { placeholder: "object_id", value: "" });
  const load = el("button", { class: "btn primary", text: "Load" });
  const out = el("div");

  const apply = async () => {
    filters.object_type = typeInput.value.trim();
    filters.object_id = idInput.value.trim();
    clear(out);
    try {
      const body = await api("/v1/audit" + qs(filters));
      const events = body.events || [];
      out.append(el("div", { class: "table-wrap" }, buildTable(
        ["When", "Actor", "Action", "Object", "Detail"],
        events.map((e) => [
          fmtTime(e.ts),
          e.actor || "—",
          el("code", { text: e.action }),
          `${e.object_type}/${e.object_id ?? ""}`,
          e.detail
            ? el("code", { style: "white-space:normal", text: JSON.stringify(e.detail).slice(0, 120) })
            : "—",
        ]),
        "No events matched.",
      )));
      if (body.next_before_id) {
        out.append(el("p", { class: "meta", text: `more available before id ${body.next_before_id}` }));
      }
    } catch (err) {
      out.append(errorCard(err));
    }
  };
  load.addEventListener("click", apply);
  main.append(el("div", { class: "toolbar" }, typeInput, idInput, load), out);
  await apply();
}

/* ---------- spend ---------- */

async function viewSpend(main) {
  main.append(el("h1", { text: "Spend" }));
  main.append(el("p", { class: "sub", text: "Derived from run attestations — one row per run, no second ledger." }));
  if (!state.tenant) {
    main.append(el("div", { class: "card empty", text: "Pick a single tenant to see spend." }));
    return;
  }
  const since = el("input", { placeholder: "since (ISO-8601, e.g. 2026-12-01T00:00:00Z)" });
  const until = el("input", { placeholder: "until (optional)" });
  const load = el("button", { class: "btn primary", text: "Apply" });
  const out = el("div");
  const apply = async () => {
    clear(out);
    try {
      const body = await api("/v1/spend" + qs({ tenant: state.tenant, since: since.value.trim(), until: until.value.trim() }));
      out.append(
        el("div", { class: "grid cols-3", style: "margin-bottom:16px" },
          statCard("Total", fmtUsd(body.total_usd), `${body.runs} run(s)`),
          statCard("Unpriced runs", String(body.unpriced_runs), "reported no cost"),
          statCard("Window", body.since ? fmtTime(body.since) : "—", body.until ? "→ " + fmtTime(body.until) : ""),
        ),
      );
      out.append(el("h2", { text: "By model" }));
      out.append(el("div", { class: "table-wrap" }, buildTable(
        ["Model", "Runs", "Cost", "Unpriced"],
        (body.by_model || []).map((m) => [
          el("code", { text: m.model }), String(m.runs), fmtUsd(m.cost_usd), String(m.unpriced),
        ]),
        "No runs in this window.",
      )));
      out.append(el("h2", { text: "By agent" }));
      out.append(el("div", { class: "table-wrap" }, buildTable(
        ["Agent", "Model", "Runs", "Cost", "Aborted", "Unpriced"],
        (body.by_agent || []).map((a) => [
          el("a", { href: `#/agents/${state.tenant}/${a.agent}`, text: a.agent }),
          el("code", { text: a.model || "unknown" }),
          String(a.runs), fmtUsd(a.cost_usd), String(a.aborted ?? 0), String(a.unpriced ?? 0),
        ]),
        "No runs in this window.",
      )));
    } catch (err) {
      out.append(errorCard(err));
    }
  };
  load.addEventListener("click", apply);
  main.append(el("div", { class: "toolbar" }, since, until, load), out);
  await apply();
}

/* ---------- transparency ---------- */

async function viewTransparency(main) {
  main.append(el("h1", { text: "Transparency" }));
  main.append(el("p", { class: "sub", text:
    "The audit ledger hashed into a Merkle tree and signed by the registry. The root is recomputed on " +
    "every request, so a row appended after you read it changes the next root." }));

  const rootOut = el("div");
  const proofOut = el("div", { style: "margin-top:18px" });
  const consistencyOut = el("div", { style: "margin-top:18px" });

  const loadRoot = async () => {
    clear(rootOut);
    try {
      const body = await api("/v1/transparency/root");
      rootOut.append(el("div", { class: "card" },
        el("div", { class: "section-head" }, el("h2", { text: "Signed root" })),
        el("dl", { class: "kv" },
          el("dt", { text: "tree_size" }), el("dd", { text: String(body.tree_size) }),
          el("dt", { text: "root_hash" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.root_hash })),
          el("dt", { text: "signed_at" }), el("dd", { text: fmtTime(body.signed_at) }),
          el("dt", { text: "signature" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.signature })),
        ),
        el("p", { class: "note", style: "margin-top:10px", text:
          "The signature is HMAC over {tree_size, root_hash, signed_at}; verify it with the registry key " +
          "you already hold. This page never asks for that key." }),
      ));
    } catch (err) {
      rootOut.append(errorCard(err));
    }
  };

  const auditId = el("input", { placeholder: "audit id", inputmode: "numeric" });
  const checkInclusion = el("button", { class: "btn primary", text: "Check inclusion" });
  checkInclusion.addEventListener("click", async () => {
    const id = Number(auditId.value.trim());
    clear(proofOut);
    if (!Number.isInteger(id) || id < 1) {
      proofOut.append(el("div", { class: "error", text: "Give the id of an audit event." }));
      return;
    }
    try {
      const body = await api(`/v1/transparency/proof${qs({ audit_id: id })}`);
      const computed = await foldToRoot(body.leaf_hash, body.proof || []);
      const matches = computed === body.root_hash;
      proofOut.append(el("div", { class: "card" },
        el("div", { class: "section-head" },
          el("h2", { text: `Event ${body.audit_id}` }),
          chip(matches ? "in the tree" : "NOT in the tree", matches ? "active" : "frozen"),
        ),
        el("dl", { class: "kv" },
          el("dt", { text: "position" }), el("dd", { text: `${body.index + 1} of ${body.tree_size}` }),
          el("dt", { text: "leaf_hash" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.leaf_hash })),
          el("dt", { text: "recomputed" }), el("dd", {}, el("code", { style: "white-space:normal", text: computed })),
          el("dt", { text: "siblings" }), el("dd", { text: String((body.proof || []).length) }),
        ),
        el("p", { class: "note", style: "margin-top:10px", text:
          "Folded from the leaf hash through " + String((body.proof || []).length) +
          " sibling hashes with SHA-256 in this browser tab. The server answered with the proof; it did not " +
          "answer whether the proof holds." }),
      ));
      if (body.leaf) {
        proofOut.append(el("div", { class: "card", style: "margin-top:12px" },
          el("pre", { class: "json", text: JSON.stringify(body.leaf, null, 2) }),
        ));
      }
    } catch (err) {
      proofOut.append(errorCard(err));
    }
  });

  const fromSize = el("input", { placeholder: "from_size", inputmode: "numeric" });
  const checkConsistency = el("button", { class: "btn", text: "Show consistency" });
  checkConsistency.addEventListener("click", async () => {
    const size = Number(fromSize.value.trim());
    clear(consistencyOut);
    if (!Number.isInteger(size) || size < 1) {
      consistencyOut.append(el("div", { class: "error", text: "Give a tree size you recorded earlier." }));
      return;
    }
    try {
      const body = await api(`/v1/transparency/consistency${qs({ from_size: size })}`);
      consistencyOut.append(el("div", { class: "card" },
        el("div", { class: "section-head" }, el("h2", { text: `Since size ${body.from_size}` })),
        el("dl", { class: "kv" },
          el("dt", { text: "then" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.from_root })),
          el("dt", { text: "now" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.root_hash })),
          el("dt", { text: "appended" }), el("dd", { text: `${body.tree_size - body.from_size} rows` }),
          el("dt", { text: "proof" }), el("dd", { text: `${(body.proof || []).length} hashes` }),
        ),
        el("p", { class: "note", style: "margin-top:10px", text:
          "Compare “then” with the root you stored at that size. If they match, every row you had is still " +
          "in the ledger and nothing was rewritten behind you." }),
      ));
    } catch (err) {
      consistencyOut.append(errorCard(err));
    }
  });

  main.append(
    el("div", { class: "toolbar" }, el("button", { class: "btn primary", text: "Load root", onclick: loadRoot })),
    rootOut,
    el("div", { class: "toolbar", style: "margin-top:18px" }, auditId, checkInclusion),
    proofOut,
    el("div", { class: "toolbar", style: "margin-top:6px" }, fromSize, checkConsistency),
    consistencyOut,
  );
  await loadRoot();
}

/* ---------- catalogs ---------- */

async function viewCatalogs(main) {
  main.append(el("h1", { text: "Catalogs" }));
  main.append(el("p", { class: "sub", text:
    "Shipped catalogue files plus registry approvals; the registry row wins on a shared name. " +
    "Ask what depends on an entry before you change it." }));

  const out = el("div");
  const impactOut = el("div", { style: "margin-top:18px" });
  let kind = "tools";

  const showObservations = async (name) => {
    clear(impactOut);
    try {
      const body = await api(
        `/v1/catalogs/tools/${encodeURIComponent(name)}/observations${qs({ tenant: state.tenant })}`,
      );
      const rows = body.observations || [];
      impactOut.append(el("div", { class: "card" },
        el("div", { class: "section-head" },
          el("h2", { text: `Schema history · ${body.tool}` }),
          body.drifted ? chip("drift", "frozen") : chip("matches the approval", "active"),
        ),
        el("dl", { class: "kv" },
          el("dt", { text: "approved" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.approved_hash || "—" })),
          el("dt", { text: "last seen" }), el("dd", {}, el("code", { style: "white-space:normal", text: body.observed_hash || "—" })),
        ),
        rows.length
          ? el("div", { class: "table-wrap", style: "margin-top:12px" }, buildTable(
              ["When", "Schema", "Server", "Reported by"],
              rows.map((row) => [
                fmtTime(row.observed_at),
                el("code", { text: shortHash(row.schema_hash) }),
                row.server ? el("code", { text: row.server }) : "—",
                row.observed_by || "—",
              ]),
              "",
            ))
          : el("div", { class: "empty", text: "No runtime has reported this tool's schema yet." }),
        el("p", { class: "note", style: "margin-top:10px", text:
          "A runtime reports the hash it read from the MCP server. When it stops matching the approved " +
          "schema the row above turns red and an audit event records both hashes." }),
      ));
    } catch (err) {
      impactOut.append(errorCard(err));
    }
  };

  const showImpact = async (name) => {
    clear(impactOut);
    try {
      const body = await api(`/v1/catalogs/${kind}/${encodeURIComponent(name)}/impact${qs({ tenant: state.tenant })}`);
      const agents = body.agents || [];
      impactOut.append(el("div", { class: "card" },
        el("div", { class: "section-head" },
          el("h2", { text: `${body.kind === "tools" ? "Tool" : "Model"} ${body.name}` }),
          chip(`${agents.length} active version${agents.length === 1 ? "" : "s"}`, agents.length ? "active" : ""),
        ),
        agents.length
          ? el("div", { class: "table-wrap" }, buildTable(
              ["Tenant", "Agent", "Owner", "Version"],
              agents.map((a) => [a.tenant, a.name, a.owner_team || "—", el("code", { text: a.semver || "—" })]),
              "",
            ))
          : el("div", { class: "empty", text: "No active version uses this. Changing it cannot break a live agent." }),
      ));
    } catch (err) {
      impactOut.append(errorCard(err));
    }
  };

  const load = async () => {
    clear(out);
    clear(impactOut);
    try {
      if (kind === "servers") {
        const body = await api(`/v1/catalogs/servers${qs({ tenant: state.tenant })}`);
        const servers = body.servers || [];
        out.append(el("div", { class: "table-wrap" }, buildTable(
          ["Server", "Transport", "Endpoint", "Fingerprint", "Status", "Source", "Tools"],
          servers.map((row) => [
            el("code", { text: row.name }),
            row.transport,
            el("code", { style: "white-space:normal", text: row.endpoint }),
            row.fingerprint ? el("code", { text: row.fingerprint }) : "—",
            // "pending" bir federasyon kaydıdır: onay bekliyor, iptal edilmiş değil.
            chip(
              row.status,
              row.status === "approved" ? "active" : row.status === "pending" ? "pending" : "rejected",
            ),
            row.source ? el("code", { text: row.source }) : "manual",
            String(row.tools ?? 0),
          ]),
          "No MCP servers registered. A tool that names a server must be registered here first.",
        )));
        return;
      }
      const body = await api(`/v1/catalogs/${kind}${qs({ tenant: state.tenant })}`);
      // API listeyi {"tools": [...]} / {"models": [...]} olarak sarar.
      const rows = body[kind] || [];
      if (!rows.length && !state.tenant) {
        out.append(el("div", { class: "note", text:
          "Catalogues are per tenant. Pick one in the header — with “All tenants” only global " +
          "entries are listed, and there are none." }));
      }
      if (kind === "skills") {
        out.append(el("div", { class: "table-wrap" }, buildTable(
          ["Skill", "Source", "Owner", "Required scopes", "Agents", "Impact"],
          rows.map((row) => [
            el("code", { text: row.name }),
            row.source === "registry" ? chip("registry", "active") : chip("catalog", ""),
            row.owner || "—",
            (row.required_scopes || []).length
              ? el("code", { text: (row.required_scopes || []).join(", ") })
              : "—",
            String(row.agents ?? 0),
            el("button", { class: "btn", text: "Who uses it", onclick: () => showImpact(row.name) }),
          ]),
          "No skills in the catalogue. A manifest that declares a skill the catalogue does not "
            + "have fails the gate.",
        )));
        return;
      }
      const table = kind === "tools"
        ? buildTable(
            ["Tool", "Source", "Owner", "Required scopes", "Approved", "Observed", "Impact"],
            rows.map((row) => [
              el("code", { text: row.name }),
              row.source === "registry" ? chip("registry", "active") : chip("catalog", ""),
              row.owner || "—",
              (row.required_scopes || []).length
                ? el("code", { text: (row.required_scopes || []).join(", ") })
                : "—",
              row.schema_hash ? el("code", { text: shortHash(row.schema_hash) }) : "—",
              row.observed_hash
                ? el("div", { style: "display:flex;gap:6px;align-items:center" },
                    el("code", { text: shortHash(row.observed_hash) }),
                    row.drift ? chip("drift", "frozen") : null,
                  )
                : "—",
              el("div", { style: "display:flex;gap:6px" },
                el("button", { class: "btn", text: "Who uses it", onclick: () => showImpact(row.name) }),
                ...(row.source === "registry"
                  ? [el("button", { class: "btn", text: "Schema", onclick: () => showObservations(row.name) })]
                  : []),
              ),
            ]),
            "No tools in the catalogue.",
          )
        : buildTable(
            ["Model", "Source", "Provider", "Note", "Impact"],
            rows.map((row) => [
              el("code", { text: row.name }),
              row.source === "registry" ? chip("registry", "active") : chip("catalog", ""),
              row.provider || "—",
              row.note || "—",
              el("button", { class: "btn", text: "Who uses it", onclick: () => showImpact(row.name) }),
            ]),
            "No models in the catalogue.",
          );
      out.append(el("div", { class: "table-wrap" }, table));
    } catch (err) {
      out.append(errorCard(err));
    }
  };

  const segments = { tools: null, skills: null, models: null, servers: null };
  const paintSegments = () => {
    for (const [key, button] of Object.entries(segments)) {
      button.className = key === kind ? "btn primary" : "btn";
    }
  };
  const pick = (next) => { if (kind !== next) { kind = next; paintSegments(); load(); } };
  segments.tools = el("button", { class: "btn primary", text: "Tools", onclick: () => pick("tools") });
  segments.skills = el("button", { class: "btn", text: "Skills", onclick: () => pick("skills") });
  segments.models = el("button", { class: "btn", text: "Models", onclick: () => pick("models") });
  segments.servers = el("button", { class: "btn", text: "MCP servers", onclick: () => pick("servers") });
  const segment = el("div", { class: "toolbar" }, segments.tools, segments.skills, segments.models,
    segments.servers);

  main.append(segment, out, impactOut);
  await load();
}

/* ---------- router ---------- */


async function render() {
  if (!state.key) {
    showShell(false);
    return;
  }
  showShell(true);
  const main = $("#main");
  clear(main);
  const route = (location.hash || "#/overview").replace(/^#\/?/, "");
  const [head, tenant, ...rest] = route.split("/");
  markTabs(head || "overview");
  try {
    if (head === "agents" && tenant && rest.length) {
      await viewAgent(main, tenant, decodeURIComponent(rest.join("/")));
    } else if (head === "frozen") {
      await viewFrozen(main);
    } else if (head === "decisions") {
      await viewDecisions(main);
    } else if (head === "audit") {
      await viewAudit(main);
    } else if (head === "spend") {
      await viewSpend(main);
    } else if (head === "transparency") {
      await viewTransparency(main);
    } else if (head === "catalogs") {
      await viewCatalogs(main);
    } else {
      await viewOverview(main);
    }
  } catch (err) {
    main.append(errorCard(err));
  }
}

/* ---------- boot ---------- */

function boot() {
  setTheme(state.theme);
  $("#keyInput").value = state.key;
  if (state.tenant) $("#tenantInput").value = state.tenant;

  $("#connectForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const existing = $(".error", $("#main"));
    if (existing) existing.remove();
    connect();
  });

  $("#themeBtn").addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
  $("#lockBtn").addEventListener("click", () => {
    sessionStorage.removeItem("docket.key");
    state.key = "";
    location.hash = "";
    showShell(false);
    $("#keyInput").focus();
  });
  $("#tenantPick").addEventListener("change", (event) => {
    state.tenant = event.target.value;
    sessionStorage.setItem("docket.tenant", state.tenant);
    render();
  });

  window.addEventListener("hashchange", render);
  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && !/input|textarea|select/i.test(document.activeElement.tagName)) {
      const search = $('input[type="search"]');
      if (search) { event.preventDefault(); search.focus(); }
    }
  });

  if (state.key) connect();
  else showShell(false);
}

boot();
