// Chat-style frontend in plain JS.
// Safety: all server/model text is inserted with textContent or text nodes (never innerHTML),
// so answers, excerpts and filenames cannot inject markup.
(function () {
  const API = window.API_BASE || "";
  const $ = (id) => document.getElementById(id);

  const SAMPLES = [
    ["sql", "How many orders did Rahul Sharma place? Count every status."],
    ["sql", "What is the total revenue from customers in Hyderabad?"],
    ["sql", "How many distinct customers have at least one order with status pending?"],
    ["documents", "What is the refund window for a delivered order?"],
    ["documents", "A customer received a Laptop Pro 14 forty-five days ago and reports a manufacturing defect. What outcomes do the policies allow, and what must support do?"],
    ["hybrid", "How many distinct customers in Hyderabad have at least one pending order, and within how many business days must a pending order be dispatched?"],
    ["hybrid", "What is the total revenue from products covered by the premium warranty, and how long does that warranty last?"],
    ["hybrid", "How many days of annual leave does customer Rahul Sharma earn from his orders?"],
    ["sql", "What's in the database?"],
  ];

  // ---------------- small DOM helper ----------------
  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (const c of children.flat()) if (c != null) node.append(c);
    return node;
  }

  // ---------------- keys (sessionStorage only) ----------------
  const store = {
    get: (k) => { try { return sessionStorage.getItem(k) || ""; } catch { return ""; } },
    set: (k, v) => { try { v ? sessionStorage.setItem(k, v) : sessionStorage.removeItem(k); } catch {} },
  };
  const userKey = () => store.get("userKey");
  const modelKey = () => store.get("modelKey");

  function renderKeyStatus() {
    for (const [badge, state, val] of [["user-key-badge", "user-key-state", userKey()], ["model-key-badge", "model-key-state", modelKey()]]) {
      $(badge).className = "dot " + (val ? "on" : "off");
      $(state).className = "state " + (val ? "on" : "off");
      $(state).textContent = val ? "set" : "not set";
    }
  }

  // ---------------- API ----------------
  async function api(path, { method = "GET", body, form, needsModel = false } = {}) {
    if (!userKey()) throw new Error("Add your user key in Settings (left panel) first.");
    const headers = { Authorization: "Bearer " + userKey() };
    if (needsModel && modelKey()) headers["X-Model-Api-Key"] = modelKey();   // server says if it is required
    if (body) headers["Content-Type"] = "application/json";
    let res;
    try {
      res = await fetch(API + path, { method, headers, body: form || (body && JSON.stringify(body)) });
    } catch {
      throw new Error("Cannot reach the server. Is the backend running?");
    }
    let data = null;
    try { data = await res.json(); } catch { /* not JSON */ }
    if (!res.ok) throw new Error(data && data.error ? data.error.message : `Request failed (HTTP ${res.status}).`);
    return data;
  }

  // ---------------- chat ----------------
  const messages = $("messages");
  const input = $("question");
  let busy = false;

  function scrollDown() { messages.scrollTop = messages.scrollHeight; }

  function addUser(text) {
    $("welcome").style.display = "none";
    messages.append(el("div", { class: "msg user" }, el("div", { class: "bubble", text })));
    scrollDown();
  }

  function addBot(content, extraClass = "") {
    const bubble = el("div", { class: "bubble" }, content);
    const msg = el("div", { class: "msg bot " + extraClass }, el("div", { class: "avatar", text: "EA" }), bubble);
    messages.append(msg);
    scrollDown();
    return msg;
  }

  // Highlight [D1] citations and "(database)" tags in the answer, using text nodes only.
  function formatAnswer(text) {
    const frag = document.createDocumentFragment();
    const re = /(\[D\d+\]|\(database\))/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) frag.append(document.createTextNode(text.slice(last, m.index)));
      frag.append(el("span", { class: m[0].startsWith("[") ? "cite" : "dbtag", text: m[0] }));
      last = m.index + m[0].length;
    }
    frag.append(document.createTextNode(text.slice(last)));
    return el("div", { class: "answer" }, frag);
  }

  function table(rows) {
    if (!rows.length) return el("div", { class: "hint", text: "No rows." });
    const cols = Object.keys(rows[0]);
    return el("div", { class: "table-wrap" },
      el("table", {},
        el("thead", {}, el("tr", {}, cols.map((c) => el("th", { text: c })))),
        el("tbody", {}, rows.map((r) => el("tr", {}, cols.map((c) => el("td", { text: r[c] === null ? "NULL" : String(r[c]) })))))
      )
    );
  }

  function section(title, body, { open = false, cls = "" } = {}) {
    const d = el("details", { class: cls }, el("summary", { text: title }), el("div", { class: "content" }, body));
    if (open) d.open = true;
    return d;
  }

  function renderAnswer(d, seconds) {
    const parts = [
      el("div", { class: "bubble-head" },
        el("span", { class: "route route-" + d.route, text: d.route }),
        el("span", { text: seconds == null ? "" : `${seconds.toFixed(1)}s` })),
      formatAnswer(d.answer),
    ];
    if (d.missing && d.missing.length) {
      parts.push(el("div", { class: "missing" },
        el("strong", { text: "Missing or limited" }),
        el("ul", {}, d.missing.map((m) => el("li", { text: m })))));
    }
    if (d.sources && d.sources.length) {
      parts.push(section(`Document excerpts (${d.sources.length})`,
        d.sources.map((s) => el("div", { class: "source" },
          el("div", { class: "doc", text: `[${s.id}] ${s.document} · chunk ${s.chunk_index}` +
            (s.matched_by && s.matched_by.length ? ` · found by ${s.matched_by.join(" + ")}` : "") }),
          el("div", { class: "text", text: s.excerpt }))),
        { open: d.sources.length <= 2 }));
    }
    if (d.sql) {
      parts.push(section("SQL that ran (read-only role)", el("pre", { text: d.sql })));
      parts.push(section(`Result rows (${d.rows.length})`, table(d.rows), { open: d.rows.length > 0 && d.rows.length <= 10 }));
    }
    if (d.rejected_sql) {
      parts.push(section(`SQL ${d.rejected_sql.stage === "validation" ? "rejected" : "failed"}: ${d.rejected_sql.reason}`,
        el("pre", { text: d.rejected_sql.sql || "(no SQL)" }), { cls: "rejected" }));
    }
    return parts;
  }

  async function send(question) {
    question = question.trim();
    if (!question || busy) return;
    busy = true; $("send").disabled = true;
    addUser(question);
    input.value = ""; autosize();
    const pending = addBot(el("div", { class: "typing" }, el("span"), el("span"), el("span")));
    const t0 = performance.now();
    try {
      const data = await api("/ask", { method: "POST", body: { question, conversation_id: currentChat }, needsModel: true });
      pending.querySelector(".bubble").replaceChildren(...renderAnswer(data, (performance.now() - t0) / 1000));
      if (data.conversation_id && data.conversation_id !== currentChat) setCurrentChat(data.conversation_id);
      loadChats();
    } catch (err) {
      pending.classList.add("error");
      pending.querySelector(".bubble").replaceChildren(el("div", { text: "⚠ " + err.message }));
    } finally {
      busy = false; $("send").disabled = false; scrollDown(); input.focus();
    }
  }

  function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 180) + "px"; }
  input.addEventListener("input", autosize);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(input.value); }
  });
  $("composer").addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });

  SAMPLES.forEach(([route, q], i) =>
    $("suggestions").append(el("button", { class: "chip", type: "button", onclick: () => send(q) },
      el("span", { class: "tag", style: `color: var(--${route})`, text: `${i + 1} · ${route}` }), q)));

  // ---------------- chat history (stored on the server, per user) ----------------
  let currentChat = store.get("chatId") || null;

  function setCurrentChat(id) {
    currentChat = id || null;
    store.set("chatId", currentChat || "");
    document.querySelectorAll("#chats li").forEach((li) => li.classList.toggle("active", li.dataset.id === currentChat));
  }

  function clearMessages() {
    messages.querySelectorAll(".msg").forEach((m) => m.remove());
    $("welcome").style.display = "";
  }

  function newChat() {
    if (busy) return;
    setCurrentChat(null);
    clearMessages();
    input.focus();
  }

  async function loadChats() {
    if (!userKey()) { $("chats").replaceChildren(); $("chats-empty").style.display = ""; return; }
    try {
      const { conversations } = await api("/conversations");
      $("chats").replaceChildren(...conversations.map((c) =>
        el("li", { "data-id": c.id, class: c.id === currentChat ? "active" : "", title: c.title,
                   onclick: () => openChat(c.id) },
          el("span", { class: "ctitle", text: c.title }),
          el("button", { class: "cdel", type: "button", title: "Delete chat", "aria-label": "Delete chat",
                         onclick: (e) => { e.stopPropagation(); deleteChat(c.id, c.title); } }, "×"))));
      $("chats-empty").style.display = conversations.length ? "none" : "";
    } catch { /* the list is a convenience; errors show up on the next action */ }
  }

  async function openChat(id) {
    if (busy) return;
    try {
      const conv = await api(`/conversations/${id}`);
      clearMessages();
      if (conv.messages.length) $("welcome").style.display = "none";
      conv.messages.forEach((m) => {
        messages.append(el("div", { class: "msg user" }, el("div", { class: "bubble", text: m.question })));
        addBot(renderAnswer(m.response, null));
      });
      setCurrentChat(conv.id);
      $("sidebar").classList.remove("open");
      scrollDown();
    } catch (err) {
      if (id === currentChat) setCurrentChat(null);   // deleted or not ours any more
      loadChats();
      addBot(el("div", { text: "⚠ " + err.message }), "error");
    }
  }

  async function deleteChat(id, title) {
    if (!confirm(`Delete the chat "${title}"?`)) return;
    try {
      await api(`/conversations/${id}`, { method: "DELETE" });
      if (id === currentChat) newChat();
      loadChats();
    } catch (err) { alert(err.message); }
  }

  $("new-chat").addEventListener("click", newChat);

  // ---------------- settings ----------------
  $("user-key").value = userKey();
  $("model-key").value = modelKey();
  $("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    store.set("userKey", $("user-key").value.trim());
    store.set("modelKey", $("model-key").value.trim());
    renderKeyStatus();
    const msg = $("settings-msg");
    msg.className = "hint"; msg.textContent = "Checking user key…";
    try {
      const me = await api("/me");
      msg.textContent = `Saved. Signed in as ${me.name}.` + (modelKey() ? "" : " Add an OpenAI API key to ask questions.");
      if (store.get("chatUser") !== me.name) {   // switched user: their own history, not the previous user's
        store.set("chatUser", me.name);
        setCurrentChat(null); clearMessages();
      }
      loadDocs(); loadChats();
      if (modelKey()) $("settings-panel").open = false;
    } catch (err) {
      msg.className = "hint error"; msg.textContent = err.message;
    }
  });
  $("clear-keys").addEventListener("click", () => {
    store.set("userKey", ""); store.set("modelKey", "");
    $("user-key").value = ""; $("model-key").value = "";
    $("settings-msg").className = "hint"; $("settings-msg").textContent = "Keys cleared.";
    $("docs").replaceChildren();
    store.set("chatUser", ""); setCurrentChat(null); clearMessages(); loadChats();
    renderKeyStatus();
  });

  // ---------------- documents ----------------
  let pollTimer = null;

  async function loadDocs() {
    clearTimeout(pollTimer);
    if (!userKey()) return;
    try {
      const { documents } = await api("/documents");
      renderDocs(documents);
      $("docs-count").textContent = documents.length ? String(documents.length) : "";
      if ($("upload-msg").classList.contains("error")) {   // the server is reachable again: clear the old error
        $("upload-msg").className = "hint"; $("upload-msg").textContent = "";
      }
      const working = documents.some((d) => d.status === "uploaded" || d.status === "processing");
      pollTimer = setTimeout(loadDocs, working ? 1500 : 10000);   // live status without a page reload
    } catch (err) {
      $("upload-msg").className = "hint error"; $("upload-msg").textContent = err.message;
    }
  }

  function renderDocs(docs) {
    $("docs").replaceChildren(...docs.map((d) =>
      el("li", {},
        el("div", { class: "name" },
          el("span", { class: "fname", title: d.filename, text: d.filename }),
          el("span", { class: "pill " + d.status, text: d.status })),
        el("div", { class: "meta", text: (d.shared ? "Shared policy" : "Your upload") + (d.chunk_count != null ? ` · ${d.chunk_count} chunks` : "") }),
        d.error ? el("div", { class: "err", text: d.error }) : null)));
  }

  async function upload(file) {
    if (!file) return;
    const msg = $("upload-msg");
    msg.className = "hint"; msg.textContent = `Uploading ${file.name}…`;
    const form = new FormData(); form.append("file", file);
    try {
      const doc = await api("/documents", { method: "POST", form });
      msg.textContent = doc.duplicate
        ? `${doc.filename} was already uploaded; reusing it (no new chunks).`
        : `${doc.filename} uploaded. Processing in the background…`;
      loadDocs();
    } catch (err) {
      msg.className = "hint error"; msg.textContent = err.message;
    } finally {
      $("file").value = "";
    }
  }

  $("file").addEventListener("change", (e) => upload(e.target.files[0]));
  const dz = $("dropzone");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("over"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("over"));
  dz.addEventListener("drop", (e) => { e.preventDefault(); dz.classList.remove("over"); upload(e.dataTransfer.files[0]); });

  // ---------------- mobile sidebar ----------------
  $("menu").addEventListener("click", () => $("sidebar").classList.toggle("open"));

  // ---------------- start ----------------
  renderKeyStatus();
  $("settings-panel").open = !userKey() || !modelKey();   // open settings until both keys are set
  loadDocs();
  loadChats();
  if (currentChat && userKey()) openChat(currentChat);    // reload keeps the open chat
  if (!userKey()) $("user-key").focus(); else input.focus();
})();
