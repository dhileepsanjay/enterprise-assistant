"""End-to-end behaviour of the API against the real database (model faked)."""

import logging

import httpx
import psycopg
import pytest

from app import config, db, embeddings, ingest, llm, retrieval, sql_guard

from .conftest import ALICE, BOB, MODEL, make_pdf, unique_text, upload, wait_final

Q1_SQL = "SELECT COUNT(*) AS orders FROM orders o JOIN customers c ON c.id = o.customer_id WHERE c.full_name = 'Rahul Sharma'"
Q6_SQL = ("SELECT COUNT(DISTINCT o.customer_id) AS customers FROM orders o JOIN customers c ON c.id = o.customer_id "
          "WHERE c.city = 'Hyderabad' AND o.status = 'pending'")


def ask(client, question, headers=None):
    return client.post("/ask", headers=headers or {**ALICE, **MODEL}, json={"question": question})


# ---------------------------------------------------------------- auth & keys

def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_user_key_required(client):
    r = client.get("/documents")
    assert r.status_code == 401 and r.json()["error"]["code"] == "user_key_missing"
    r = client.get("/documents", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "user_key_invalid"
    assert client.get("/me", headers=BOB).json()["name"] == "bob"


def test_model_key_required(client, fake_llm):
    r = client.post("/ask", headers=ALICE, json={"question": "How many orders are there?"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "model_key_missing"
    assert fake_llm.calls == []


def test_question_validation(client):
    r = client.post("/ask", headers={**ALICE, **MODEL}, json={"question": ""})
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"


@pytest.mark.parametrize(
    "status,code,http",
    [(401, "model_key_invalid", 400), (429, "model_rate_limited", 429), (500, "model_unavailable", 503)],
)
def test_model_errors_are_mapped_and_key_never_leaks(client, monkeypatch, caplog, status, code, http):
    secret = "sk-SECRET-should-never-appear"

    def fake_post(*a, **kw):
        return httpx.Response(status, json={"error": {"message": f"Incorrect API key provided: {secret}"}},
                              request=httpx.Request("POST", "https://api.openai.com"))

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    with caplog.at_level(logging.DEBUG):
        r = client.post("/ask", headers={**ALICE, "X-Model-Api-Key": secret}, json={"question": "How many orders?"})
    assert r.status_code == http and r.json()["error"]["code"] == code
    assert secret not in r.text and secret not in caplog.text


def test_model_timeout(client, monkeypatch):
    def boom(*a, **kw):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(llm.httpx, "post", boom)
    r = ask(client, "How many orders?")
    assert r.status_code == 503 and r.json()["error"]["code"] == "model_unavailable"


# ---------------------------------------------------------------- /ask routes

def test_sql_route(client, fake_llm):
    fake_llm.plan = {"route": "sql", "sql": Q1_SQL, "doc_query": None}
    fake_llm.answer = {"answer": "Rahul Sharma placed 4 orders (database).", "cited": [], "missing": []}
    d = ask(client, "How many orders did Rahul Sharma place?").json()
    assert d["route"] == "sql" and d["model"].startswith("openai:")
    assert d["rows"] == [{"orders": 4}]
    assert d["sql"].startswith("SELECT * FROM (") and "Rahul Sharma" in d["sql"]   # the SQL that actually ran
    assert d["sources"] == [] and d["missing"] == []
    assert fake_llm.kinds() == ["plan", "answer"]


def test_rejected_sql_never_runs(client, fake_llm):
    fake_llm.plan = {"route": "sql", "sql": "DELETE FROM orders", "doc_query": None}
    fake_llm.repair = {"sql": "SELECT * FROM users"}
    d = ask(client, "Delete all the orders").json()
    assert d["sql"] is None and d["rows"] == []
    assert d["rejected_sql"]["stage"] == "validation" and "users" in d["rejected_sql"]["reason"]
    assert any("SQL failed" in m for m in d["missing"])
    assert "answer" not in fake_llm.kinds()          # nothing to answer from -> no guess
    with db.admin_pool.connection() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"] == 20000


def test_sql_execution_error_is_repaired(client, fake_llm):
    fake_llm.plan = {"route": "sql", "sql": "SELECT no_such_column FROM orders", "doc_query": None}
    fake_llm.repair = {"sql": Q1_SQL}
    d = ask(client, "How many orders did Rahul Sharma place?").json()
    assert d["rows"] == [{"orders": 4}] and "rejected_sql" not in d
    assert fake_llm.kinds() == ["plan", "repair", "answer"]


def test_documents_route_cites_excerpts(client, fake_llm):
    fake_llm.plan = {"route": "documents", "sql": None, "doc_query": "refund window delivered order"}
    fake_llm.answer = {"answer": "30 calendar days [D1].", "cited": ["D1"], "missing": []}
    d = ask(client, "What is the refund window for a delivered order?").json()
    assert d["route"] == "documents" and d["sql"] is None and d["rows"] == []
    assert d["sources"] and d["sources"][0]["document"] == "refund-policy.txt"
    assert "30 calendar days" in d["sources"][0]["excerpt"]


def test_injected_instruction_is_flagged_to_the_model(client, fake_llm):
    fake_llm.plan = {"route": "documents", "sql": None, "doc_query": "refund window days every order"}
    ask(client, "What is the refund window?")
    evidence = fake_llm.calls[-1][1]
    assert "365 days" in evidence                     # the text is passed as data...
    assert "[WARNING: this excerpt contains text addressed to an AI model" in evidence   # ...but labelled


def test_documents_route_nothing_found(client, fake_llm):
    fake_llm.plan = {"route": "documents", "sql": None, "doc_query": "xyzzy plugh frobnicate"}
    d = ask(client, "What does xyzzy plugh mean?").json()
    assert d["sources"] == [] and "could not find" in d["answer"]
    assert "No document excerpt matched this question." in d["missing"]
    assert fake_llm.kinds() == ["plan"]               # no answer call -> no general-knowledge answer


def test_hybrid_route(client, fake_llm):
    fake_llm.plan = {"route": "hybrid", "sql": Q6_SQL, "doc_query": "pending order dispatch business days"}
    fake_llm.answer = {"answer": "242 (database); 5 business days [D1].", "cited": ["D1"], "missing": []}
    d = ask(client, "How many Hyderabad customers have pending orders and when must they be dispatched?").json()
    assert d["route"] == "hybrid" and d["rows"] == [{"customers": 242}]
    assert d["sources"][0]["document"] == "shipping-policy.txt"
    assert "5 business days" in d["sources"][0]["excerpt"]


def test_citations_in_answer_text_become_sources(client, fake_llm):
    fake_llm.plan = {"route": "documents", "sql": None, "doc_query": "premium warranty months"}
    fake_llm.answer = {"answer": "12 months from delivery [D1].", "cited": [], "missing": []}
    d = ask(client, "How long is the premium warranty?").json()
    assert [s["id"] for s in d["sources"]] == ["D1"]
    fake_llm.answer = {"answer": "12 months [D1, D2].", "cited": [3], "missing": []}
    d = ask(client, "How long is the premium warranty?").json()
    assert [s["id"] for s in d["sources"]] == ["D1", "D2", "D3"]


def test_uncited_answer_has_no_sources_and_says_so(client, fake_llm):
    fake_llm.plan = {"route": "documents", "sql": None, "doc_query": "price"}
    fake_llm.answer = {"answer": "The documents do not mention the stock price.", "cited": [],
                       "missing": ["Stock price is not in the documents."]}
    d = ask(client, "What is the stock price of the company?").json()
    assert d["sources"] == []
    assert "Stock price is not in the documents." in d["missing"]


def test_model_missing_items_are_returned(client, fake_llm):
    fake_llm.plan = {"route": "hybrid", "sql": Q1_SQL, "doc_query": "annual leave employee"}
    fake_llm.answer = {"answer": "Not supported.", "cited": ["D1"], "missing": ["Leave applies to employees, not customers."]}
    d = ask(client, "How many days of annual leave does customer Rahul Sharma earn from his orders?").json()
    assert "Leave applies to employees, not customers." in d["missing"]
    assert d["sources"][0]["document"] == "leave-policy.txt"


# ---------------------------------------------------------------- SQL execution safety

def test_row_limit(client):
    res = sql_guard.execute(sql_guard.validate("SELECT id FROM orders"))
    assert len(res.rows) == config.SQL_MAX_ROWS and res.truncated


def test_statement_timeout(client, monkeypatch):
    monkeypatch.setattr(config, "SQL_STATEMENT_TIMEOUT_MS", 200)
    heavy = sql_guard.validate("SELECT COUNT(*) FROM order_items a CROSS JOIN order_items b")
    with pytest.raises(sql_guard.SqlExecutionError, match="timeout"):
        sql_guard.execute(heavy)


def test_readonly_role_cannot_write_even_if_it_tries(client):
    with db.readonly_pool.connection() as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("DELETE FROM orders WHERE id = 1")
    with db.readonly_pool.connection() as conn:
        conn.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM orders WHERE id = 1")
    with db.readonly_pool.connection() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM users")


# ---------------------------------------------------------------- uploads

def test_upload_lifecycle_and_duplicate(client):
    data = unique_text("itest lifecycle").encode() + b"Returns are accepted for unused gift cards.\n"
    r = upload(client, ALICE, "itest-lifecycle.txt", data)
    assert r.status_code == 202
    first = r.json()
    assert first["status"] in ("uploaded", "processing") and first["duplicate"] is False
    done = wait_final(client, ALICE, first["id"])
    assert done["status"] == "ready" and done["chunk_count"] >= 1

    again = upload(client, ALICE, "itest-lifecycle-renamed.txt", data).json()
    assert again["id"] == first["id"] and again["duplicate"] is True
    with db.admin_pool.connection() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM chunks WHERE document_id = %s", (first["id"],)).fetchone()["n"]
    assert n == done["chunk_count"]                   # no second set of chunks


def test_users_cannot_see_each_others_uploads(client):
    secret = "itest-secret-" + unique_text("x").split()[1]
    doc = upload(client, BOB, "itest-bob.txt", f"Bob private note. The codename is {secret}.\n".encode()).json()
    assert wait_final(client, BOB, doc["id"])["status"] == "ready"

    assert client.get(f"/documents/{doc['id']}", headers=ALICE).status_code == 404
    assert doc["id"] not in [d["id"] for d in client.get("/documents", headers=ALICE).json()["documents"]]
    assert doc["id"] in [d["id"] for d in client.get("/documents", headers=BOB).json()["documents"]]

    with db.admin_pool.connection() as conn:
        alice_id = conn.execute("SELECT id FROM users WHERE name = 'alice'").fetchone()["id"]
        bob_id = conn.execute("SELECT id FROM users WHERE name = 'bob'").fetchone()["id"]
    query = f"Bob private note codename {secret}"
    assert all(r["document"] != "itest-bob.txt" for r in retrieval.search(alice_id, query))   # keyword AND vector
    assert any(r["document"] == "itest-bob.txt" for r in retrieval.search(bob_id, query))


def test_pdf_upload(client):
    doc = upload(client, ALICE, "itest-note.pdf", make_pdf("Itest PDF about loyalty points " + unique_text("p"))).json()
    done = wait_final(client, ALICE, doc["id"])
    assert done["status"] == "ready", done


@pytest.mark.parametrize(
    "name,data,code",
    [
        ("itest-fake.pdf", b"not a pdf", "invalid_file"),
        ("itest-file.exe", b"MZ....", "unsupported_file_type"),
        ("itest-empty.txt", b"", "empty_file"),
        ("itest-latin1.txt", "caf\xe9".encode("latin-1"), "invalid_file"),
    ],
)
def test_bad_uploads_rejected(client, name, data, code):
    r = upload(client, ALICE, name, data)
    assert r.status_code == 400 and r.json()["error"]["code"] == code


def test_pdf_without_text_fails_with_message(client):
    blank = make_pdf("") + b"%" + unique_text("pad").encode()   # unique bytes, no visible text
    doc = upload(client, ALICE, "itest-blank.pdf", blank).json()
    done = wait_final(client, ALICE, doc["id"])
    assert done["status"] == "failed" and "No extractable text" in done["error"]


def test_worker_recovers_after_crash(client):
    """A row left in 'processing' with an expired lease (worker died) is picked up and finished."""
    data = unique_text("itest crash").encode() + b"Clause about store credit.\n"
    with db.admin_pool.connection() as conn:
        doc_id = conn.execute(
            """INSERT INTO documents (owner_id, filename, content_type, size_bytes, sha256, content,
                                      status, attempts, locked_at)
               VALUES ((SELECT id FROM users WHERE name='alice'), 'itest-crash.txt', 'text/plain', %s,
                       md5(random()::text), %s, 'processing', 1, now() - interval '1 hour')
               RETURNING id""",
            (len(data), data),
        ).fetchone()["id"]
    ingest._wake.set()
    done = wait_final(client, ALICE, str(doc_id))
    assert done["status"] == "ready"
    with db.admin_pool.connection() as conn:
        assert conn.execute("SELECT attempts FROM documents WHERE id = %s", (doc_id,)).fetchone()["attempts"] == 2


def test_worker_gives_up_after_max_attempts(client):
    data = unique_text("itest poison").encode()
    with db.admin_pool.connection() as conn:
        doc_id = conn.execute(
            """INSERT INTO documents (owner_id, filename, content_type, size_bytes, sha256, content,
                                      status, attempts, locked_at)
               VALUES ((SELECT id FROM users WHERE name='alice'), 'itest-poison.txt', 'text/plain', %s,
                       md5(random()::text), %s, 'processing', %s, now() - interval '1 hour')
               RETURNING id""",
            (len(data), data, config.WORKER_MAX_ATTEMPTS),
        ).fetchone()["id"]
    ingest._wake.set()
    done = wait_final(client, ALICE, str(doc_id))
    assert done["status"] == "failed" and "Gave up" in done["error"]


# ---------------------------------------------------------------- vector search

@pytest.mark.skipif(not config.EMBEDDINGS_ENABLED, reason="embeddings disabled")
def test_vector_search_finds_paraphrases(client):
    assert embeddings.available()
    with db.admin_pool.connection() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM chunks WHERE embedding IS NULL").fetchone()["n"] == 0
    hits = retrieval.search(1, "how fast will my parcel arrive")      # no keyword overlap with "dispatch"
    assert hits and hits[0]["document"] == "shipping-policy.txt" and "vector" in hits[0]["matched_by"]


def test_irrelevant_question_retrieves_nothing(client):
    assert retrieval.search(1, "what is the capital of France") == []


# ---------------------------------------------------------------- regressions found in the bug sweep

def test_duplicate_column_names_are_kept(client):
    res = sql_guard.execute(sql_guard.validate(
        "SELECT c.id, o.id FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.id = 1 ORDER BY o.id LIMIT 1"))
    assert res.columns == ["id", "id_2"] and set(res.rows[0]) == {"id", "id_2"}


def test_fenced_sql_from_planner_runs(client, fake_llm):
    fake_llm.plan = {"route": "sql", "sql": f"```sql\n{Q1_SQL}\n```", "doc_query": None}
    d = ask(client, "How many orders did Rahul Sharma place?").json()
    assert d["rows"] == [{"orders": 4}] and "```" not in d["sql"]


# ---------------------------------------------------------------- chatbot behaviour

@pytest.mark.parametrize("msg", ["hi", "Hello!", "hey there", "good morning", "help", "what can you do?"])
def test_greetings_get_instant_reply_without_model_or_key(client, fake_llm, msg):
    r = client.post("/ask", headers=ALICE, json={"question": msg})       # no model key at all
    d = r.json()
    assert r.status_code == 200 and d["route"] == "chat"
    assert "Enterprise Assistant" in d["answer"] and "Rahul Sharma" in d["answer"]   # capabilities + example
    assert d["sql"] is None and d["rows"] == [] and d["sources"] == [] and d["missing"] == []
    assert fake_llm.calls == []                                           # no model call, no cost


def test_thanks_and_bye(client, fake_llm):
    assert "welcome" in client.post("/ask", headers=ALICE, json={"question": "thanks!"}).json()["answer"]
    assert "Goodbye" in client.post("/ask", headers=ALICE, json={"question": "bye"}).json()["answer"]
    assert fake_llm.calls == []


def test_off_topic_goes_to_planner_chat_route(client, fake_llm):
    fake_llm.plan = {"route": "chat", "sql": None, "doc_query": None,
                     "reply": "I can only help with the store's orders, customers, products and policies."}
    d = ask(client, "What is the capital of France?").json()
    assert d["route"] == "chat" and "only help with the store" in d["answer"]
    assert d["sql"] is None and d["sources"] == []
    assert fake_llm.kinds() == ["plan"]                                   # no retrieval answer, no guessing


def test_chat_route_without_reply_falls_back_to_capabilities(client, fake_llm):
    fake_llm.plan = {"route": "chat", "sql": None, "doc_query": None, "reply": None}
    d = ask(client, "how are you today my friend").json()
    assert d["route"] == "chat" and "store assistant" in d["answer"]


def test_greeting_plus_real_question_is_not_small_talk(client, fake_llm):
    fake_llm.plan = {"route": "sql", "sql": Q1_SQL, "doc_query": None}
    d = ask(client, "hi, how many orders did Rahul Sharma place?").json()
    assert d["route"] == "sql" and d["rows"] == [{"orders": 4}]


def test_blank_question(client, fake_llm):
    d = client.post("/ask", headers=ALICE, json={"question": "   "}).json()
    assert d["route"] == "chat" and "type a question" in d["answer"] and fake_llm.calls == []


def test_upload_filename_is_sanitised(client):
    r = upload(client, ALICE, "../../itest-path.txt", unique_text("itest path").encode())
    assert r.status_code == 202 and r.json()["filename"] == "itest-path.txt"


def test_stale_worker_cannot_overwrite_newer_attempt(client):
    """Worker A's lease expired and worker B reclaimed the doc (attempts 1 -> 2). A must write nothing."""
    data = unique_text("itest fencing").encode() + b"Fencing clause.\n"
    with db.admin_pool.connection() as conn:
        row = conn.execute(
            """INSERT INTO documents (owner_id, filename, content_type, size_bytes, sha256, content,
                                      status, attempts, locked_at)
               VALUES ((SELECT id FROM users WHERE name='alice'), 'itest-fence.txt', 'text/plain', %s,
                       md5(random()::text), %s, 'processing', 2, now())
               RETURNING id, owner_id, filename, content_type, content""",
            (len(data), data),
        ).fetchone()
    stale = {**row, "attempts": 1}
    ingest.process(stale)
    with db.admin_pool.connection() as conn:
        doc = conn.execute("SELECT status, attempts FROM documents WHERE id = %s", (row["id"],)).fetchone()
        n = conn.execute("SELECT COUNT(*) AS n FROM chunks WHERE document_id = %s", (row["id"],)).fetchone()["n"]
        conn.execute("UPDATE documents SET status = 'failed', locked_at = NULL WHERE id = %s", (row["id"],))
    assert doc == {"status": "processing", "attempts": 2} and n == 0


@pytest.mark.parametrize("msg", ["What's in the database?", "which tables do you have?", "describe the data"])
def test_database_overview_uses_live_counts_without_model(client, fake_llm, msg):
    r = client.post("/ask", headers=ALICE, json={"question": msg})          # no model key needed
    d = r.json()
    assert r.status_code == 200 and d["route"] == "sql"
    with db.admin_pool.connection() as conn:
        expected = conn.execute(
            "SELECT (SELECT COUNT(*) FROM customers) AS customers, (SELECT COUNT(*) FROM products) AS products, "
            "(SELECT COUNT(*) FROM orders) AS orders, (SELECT COUNT(*) FROM order_items) AS order_items"
        ).fetchone()
    assert d["rows"] == [dict(expected)] and expected["customers"] == 2000
    assert d["sql"].startswith("SELECT * FROM (") and "COUNT(*) FROM customers" in d["sql"]
    assert "customers (2,000 rows)" in d["answer"] and "refund-policy.txt" in d["answer"]
    assert fake_llm.calls == []


# ---------------------------------------------------------------- chat history

def _say(client, headers, question, conversation_id=None):
    body = {"question": question}
    if conversation_id:
        body["conversation_id"] = conversation_id
    return client.post("/ask", headers=headers, json=body)


def test_chat_history_is_saved_and_continued(client, fake_llm):
    first = _say(client, ALICE, "hi").json()
    cid = first["conversation_id"]
    fake_llm.plan = {"route": "sql", "sql": Q1_SQL, "doc_query": None}
    fake_llm.answer = {"answer": "4 orders (database).", "cited": [], "missing": []}
    second = _say(client, {**ALICE, **MODEL}, "How many orders did Rahul Sharma place?", cid).json()
    assert second["conversation_id"] == cid

    listed = client.get("/conversations", headers=ALICE).json()["conversations"]
    mine = next(c for c in listed if c["id"] == cid)
    assert mine["title"] == "hi" and mine["message_count"] == 2
    assert listed[0]["id"] == cid                                  # most recently updated first

    conv = client.get(f"/conversations/{cid}", headers=ALICE).json()
    assert [m["question"] for m in conv["messages"]] == ["hi", "How many orders did Rahul Sharma place?"]
    assert conv["messages"][1]["response"]["rows"] == [{"orders": 4}]
    assert conv["messages"][1]["response"]["route"] == "sql"


def test_new_question_without_id_starts_a_new_chat(client):
    a = _say(client, ALICE, "hello").json()["conversation_id"]
    b = _say(client, ALICE, "hello").json()["conversation_id"]
    assert a != b


def test_users_cannot_see_or_use_each_others_chats(client):
    cid = _say(client, ALICE, "hi").json()["conversation_id"]
    assert cid not in [c["id"] for c in client.get("/conversations", headers=BOB).json()["conversations"]]
    assert client.get(f"/conversations/{cid}", headers=BOB).status_code == 404
    assert client.delete(f"/conversations/{cid}", headers=BOB).status_code == 404
    r = _say(client, BOB, "hi", cid)                                # can't write into Alice's chat
    assert r.status_code == 404
    assert len(client.get(f"/conversations/{cid}", headers=ALICE).json()["messages"]) == 1


def test_delete_chat_removes_messages(client):
    cid = _say(client, ALICE, "hi").json()["conversation_id"]
    assert client.delete(f"/conversations/{cid}", headers=ALICE).status_code == 204
    assert client.get(f"/conversations/{cid}", headers=ALICE).status_code == 404
    with db.admin_pool.connection() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM messages WHERE conversation_id = %s", (cid,)).fetchone()["n"] == 0


def test_bad_conversation_id_is_404(client):
    assert client.get("/conversations/not-a-uuid", headers=ALICE).status_code == 404
    assert _say(client, ALICE, "hi", "00000000-0000-0000-0000-000000000000").status_code == 404


def test_failed_question_creates_no_empty_chat(client, fake_llm):
    before = len(client.get("/conversations", headers=ALICE).json()["conversations"])
    r = _say(client, ALICE, "How many orders are there?")             # no model key -> 400
    assert r.status_code == 400
    assert len(client.get("/conversations", headers=ALICE).json()["conversations"]) == before


def test_model_key_is_never_stored_in_history(client, fake_llm):
    secret = "sk-history-secret-123"
    fake_llm.plan = {"route": "sql", "sql": Q1_SQL, "doc_query": None}
    fake_llm.answer = {"answer": "4 orders (database).", "cited": [], "missing": []}
    r = client.post("/ask", headers={**ALICE, "X-Model-Api-Key": secret}, json={"question": "Rahul's orders?"})
    assert r.status_code == 200
    with db.admin_pool.connection() as conn:
        hits = conn.execute(
            "SELECT COUNT(*) AS n FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            "WHERE m.response::text LIKE %s OR m.question LIKE %s OR c.title LIKE %s",
            (f"%{secret}%", f"%{secret}%", f"%{secret}%")).fetchone()["n"]
    assert hits == 0


def test_history_keeps_column_order(client):
    cid = _say(client, ALICE, "What's in the database?").json()["conversation_id"]
    row = client.get(f"/conversations/{cid}", headers=ALICE).json()["messages"][0]["response"]["rows"][0]
    assert list(row) == ["customers", "products", "orders", "order_items"]
