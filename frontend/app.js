// Plain JS frontend. All dynamic text is inserted with textContent (no innerHTML), so answers,
// excerpts and filenames cannot inject markup.
(function () {
  const API = window.API_BASE || "";
  const $ = (id) => document.getElementById(id);

  const SAMPLES = [
    "How many orders did Rahul Sharma place? Count every status.",
    "What is the total revenue from customers in Hyderabad?",
    "How many distinct customers have at least one order with status pending?",
    "What is the refund window for a delivered order?",
    "A customer received a Laptop Pro 14 forty-five days ago and reports a manufacturing defect. What outcomes do the policies allow, and what must support do?",
    "How many distinct customers in Hyderabad have at least one pending order, and within how many business days must a pending order be dispatched?",
    "What is the total revenue from products covered by the premium warranty, and how long does that warranty last?",
    "How many days of annual leave does customer Rahul Sharma earn from his orders?",
  ];

  // ---------- keys (sessionStorage only) ----------
  const store = {
    get: (k) => { try { return sessionStorage.getItem(k) || ""; } catch { return ""; } },
    set: (k, v) => { try { v ? sessionStorage.setItem(k, v) : sessionStorage.removeItem(k); } catch {} },
  };
  const userKey = () => store.get("userKey");
  const modelKey = () => store.get("modelKey");

  function renderKeyStatus() {
    const u = $("user-key-badge"), m = $("model-key-badge");
    u.textContent = "User key: " + (userKey() ? "set" : "not set");
    u.className = "badge " + (userKey() ? "on" : "off");
    m.textContent = "Model key: " + (modelKey() ? "set" : "not set");
    m.className = "badge " + (modelKey() ? "on" : "off");
  }

  // ---------- errors ----------
  function showError(msg) { const e = $("error"); e.textContent = msg; e.classList.remove("hidden"); }
  function clearError() { $("error").classList.add("hidden"); }

  async function api(path, { method = "GET", body, form, needsModel = false } = {}) {
    if (!userKey()) throw new Error("Set your user key in Settings first.");
    if (needsModel && !modelKey()) throw new Error("Set your OpenAI API key in Settings first.");
    const headers = { Authorization: "Bearer " + userKey() };
    if (needsModel) headers["X-Model-Api-Key"] = modelKey();
    if (body) headers["Content-Type"] = "application/json";
    let res;
    try {
      res = await fetch(API + path, { method, headers, body: form || (body && JSON.stringify(body)) });
    } catch {
      throw new Error("Cannot reach the server. Is the backend running?");
    }
    let data = null;
    try { data = await res.json(); } catch { /* non-JSON error page */ }
    if (!res.ok) {
      const msg = data && data.error ? data.error.message : `Request failed (HTTP ${res.status}).`;
      throw new Error(msg);
    }
    return data;
  }

  // ---------- tabs ----------
  document.querySelectorAll(".tab").forEach((btn) =>
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".panel").forEach((p) => p.classList.add("hidden"));
      $("tab-" + btn.dataset.tab).classList.remove("hidden");
      clearError();
      if (btn.dataset.tab === "documents") loadDocs();
    })
  );

  // ---------- settings ----------
  $("user-key").value = userKey();
  $("model-key").value = modelKey();
  $("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    store.set("userKey", $("user-key").value.trim());
    store.set("modelKey", $("model-key").value.trim());
    renderKeyStatus();
    clearError();
    $("settings-msg").textContent = "Saved. Checking user key…";
    try {
      const me = await api("/me");
      $("settings-msg").textContent = `Saved. Signed in as ${me.name}.`;
    } catch (err) {
      $("settings-msg").textContent = "";
      showError(err.message);
    }
  });
  $("clear-keys").addEventListener("click", () => {
    store.set("userKey", ""); store.set("modelKey", "");
    $("user-key").value = ""; $("model-key").value = "";
    $("settings-msg").textContent = "Keys cleared.";
    renderKeyStatus();
  });

  // ---------- ask ----------
  SAMPLES.forEach((q, i) => {
    const o = document.createElement("option");
    o.value = q; o.textContent = `${i + 1}. ${q}`;
    $("samples").appendChild(o);
  });
  $("samples").addEventListener("change", (e) => { if (e.target.value) $("question").value = e.target.value; });

  $("ask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    const btn = $("ask-btn");
    btn.disabled = true; btn.textContent = "Thinking…";
    const t0 = performance.now();
    try {
      const data = await api("/ask", { method: "POST", body: { question: $("question").value }, needsModel: true });
      renderAnswer(data, performance.now() - t0);
    } catch (err) {
      $("result").classList.add("hidden");
      showError(err.message);
    } finally {
      btn.disabled = false; btn.textContent = "Ask";
    }
  });

  function renderAnswer(d, ms) {
    $("result").classList.remove("hidden");
    const r = $("route"); r.textContent = d.route; r.className = "route " + d.route;
    $("elapsed").textContent = `${(ms / 1000).toFixed(1)}s`;
    $("answer").textContent = d.answer;

    const missing = $("missing"); missing.replaceChildren();
    (d.missing || []).forEach((m) => { const li = document.createElement("li"); li.textContent = m; missing.appendChild(li); });
    $("missing-box").classList.toggle("hidden", !(d.missing || []).length);

    $("rejected-box").classList.toggle("hidden", !d.rejected_sql);
    if (d.rejected_sql) {
      $("rejected-reason").textContent = `Failed ${d.rejected_sql.stage}: ${d.rejected_sql.reason}`;
      $("rejected-sql").textContent = d.rejected_sql.sql || "(none)";
    }

    $("sql-box").classList.toggle("hidden", !d.sql);
    if (d.sql) {
      $("sql").textContent = d.sql;
      $("row-count").textContent = `(${d.rows.length})`;
      renderTable($("rows"), d.rows);
    }

    const src = $("sources"); src.replaceChildren();
    (d.sources || []).forEach((s) => {
      const div = document.createElement("div"); div.className = "source";
      const h = document.createElement("div"); h.className = "doc";
      h.textContent = `[${s.id}] ${s.document} (chunk ${s.chunk_index})`;
      const p = document.createElement("pre"); p.textContent = s.excerpt;
      div.append(h, p); src.appendChild(div);
    });
    $("sources-box").classList.toggle("hidden", !(d.sources || []).length);
  }

  function renderTable(table, rows) {
    table.replaceChildren();
    if (!rows.length) { const tr = table.insertRow(); tr.insertCell().textContent = "No rows."; return; }
    const cols = Object.keys(rows[0]);
    const head = table.createTHead().insertRow();
    cols.forEach((c) => { const th = document.createElement("th"); th.textContent = c; head.appendChild(th); });
    const body = table.createTBody();
    rows.forEach((row) => {
      const tr = body.insertRow();
      cols.forEach((c) => { tr.insertCell().textContent = row[c] === null ? "NULL" : String(row[c]); });
    });
  }

  // ---------- documents ----------
  let pollTimer = null;

  async function loadDocs() {
    if (!userKey()) { showError("Set your user key in Settings first."); return; }
    try {
      const { documents } = await api("/documents");
      renderDocs(documents);
      const busy = documents.some((d) => d.status === "uploaded" || d.status === "processing");
      clearTimeout(pollTimer);
      if (busy || !$("tab-documents").classList.contains("hidden")) {
        pollTimer = setTimeout(loadDocs, busy ? 1500 : 5000);
      }
    } catch (err) { showError(err.message); }
  }

  function renderDocs(docs) {
    const tbody = $("docs").tBodies[0]; tbody.replaceChildren();
    docs.forEach((d) => {
      const tr = tbody.insertRow();
      tr.insertCell().textContent = d.filename;
      tr.insertCell().textContent = d.shared ? "shared (company)" : "you";
      const st = tr.insertCell(); st.textContent = d.status; st.className = "status " + d.status;
      tr.insertCell().textContent = d.chunk_count ?? "";
      tr.insertCell().textContent = d.error || "";
      tr.insertCell().textContent = new Date(d.created_at).toLocaleString();
    });
  }

  $("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    const f = $("file").files[0];
    if (!f) return;
    const form = new FormData(); form.append("file", f);
    $("upload-btn").disabled = true;
    try {
      const doc = await api("/documents", { method: "POST", form });
      $("upload-msg").textContent = doc.duplicate
        ? `"${doc.filename}" was already uploaded; reusing document ${doc.id} (no new chunks).`
        : `Uploaded "${doc.filename}" as ${doc.id}. Processing in the background…`;
      $("file").value = "";
      loadDocs();
    } catch (err) { showError(err.message); }
    finally { $("upload-btn").disabled = false; }
  });

  renderKeyStatus();
  if (!userKey() || !modelKey()) {
    document.querySelector('.tab[data-tab="settings"]').click();
  }
})();
