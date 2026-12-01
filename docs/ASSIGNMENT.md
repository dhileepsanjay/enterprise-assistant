# Take-home: enterprise assistant

Thanks for taking this on. Your task is to build a small web app, with a backend and a simple frontend, that answers plain-English questions about a store. It uses two sources of truth:

- **Structured data:** a Postgres database of customers, products, orders, and order items.
- **Unstructured data:** the policy documents in `documents/`.

The person asking does not write SQL and does not know which document to open. Your system decides where to look, gets the facts, and answers only from what it found.

I care more about a small system that works and is honest about its limits than a large one that is half finished. If you run out of time, cut scope and tell me what you cut and why.

## Stack and tools

- **API:** Node.js is preferred. Another language is fine if your README explains how to run it.
- **Frontend:** Any framework, or plain HTML and JavaScript. It should be simple and clear. Polished UI is a bonus.
- **Database:** Postgres is required, and you must query the data in this repo. The image includes the `pgvector` extension, so you can store embeddings in the same database.
- **Model:** Use any LLM and embedding provider you like. List every environment variable I need in `.env.example`. Never commit a real API key, and never put your own key in the deployed app. I will paste my own key into the UI (see [Model API key](#model-api-key)).
- **AI assistants:** You may use an AI coding assistant. You must be able to explain and change every line you submit. In the interview I will ask you to change part of your code live.

## What is already here

| Path | Purpose |
| --- | --- |
| `docker-compose.yml` | Postgres 16 with pgvector, on port **54329** |
| `seed/` | Schema and data, loaded the first time the database starts |
| `documents/` | Six policy files: refund, shipping, warranty, product notes, support guidelines, and employee leave |
| `docs/DATA.md` | What each table means, and how revenue is calculated |
| `docs/sample-questions.md` | Eight questions your system must answer |
| `.env.example` | Local connection string |

There is no API or frontend in this repo. Building them is your job.

## Start the database

```bash
docker compose up -d
docker compose ps
```

Connection string:

```text
postgresql://app:app@localhost:54329/enterprise
```

This password is only for this local database.

The seed scripts run only when the data volume is empty. To reset everything:

```bash
docker compose down -v
docker compose up -d
```

List the tables:

```bash
docker compose exec postgres psql -U app -d enterprise -c '\dt'
```

The `app` user is a superuser. Use it for migrations and for your own tables. **Do not use it to run SQL that the model generates.** Create a separate read-only role for that in your migrations (see [Safety requirements](#safety-requirements)).

## What to build

Build one backend service with clear modules (for example `api`, `worker`, `sql`, `retrieval`), and a frontend that calls it. You don't need separate microservices.

### `POST /documents`

- Accept a PDF or TXT file upload.
- Save the file's metadata in Postgres.
- Return a document id right away. Do not wait for processing to finish.
- Process the file in the background: extract the text, split it into chunks, embed or index the chunks, and mark the document ready.
- Status moves from `uploaded` to `processing`, and then to `ready` or `failed`.
- If the same user uploads the same file twice, you must not create a second set of chunks.

### `GET /documents/:id`

Return the document's status. If processing failed, include a short error message. Users can only see their own documents.

### `POST /ask`

Request:

```json
{ "question": "Which Hyderabad customers have pending orders, and what shipping promise applies?" }
```

Response:

```json
{
  "route": "hybrid",
  "answer": "...",
  "sql": "SELECT ...",
  "rows": [],
  "sources": [{ "document": "shipping-policy.txt", "excerpt": "..." }],
  "missing": []
}
```

- `route` is one of `sql`, `documents`, or `hybrid`:
  - `sql` when the database alone answers the question.
  - `documents` when the documents alone answer it.
  - `hybrid` when the answer needs both.
- `sql` is `null` and `rows` is empty when no SQL ran. `sources` is empty when no document was used.
- In a hybrid answer, make it clear which fact came from the database and which came from a document.
- `missing` is a list of short strings. Use it for any part of the question you could not support with data. Do not fill a gap with a guess.
- If retrieval finds nothing relevant, say so. Do not answer from the model's general knowledge.
- Do not send the whole database or every document to the model. Send only what the question needs.

### Who can see what

- The seed tables are shared company data. Every user can query them.
- The six files in `documents/` are shared company policies. Every user can search them. Load them with your upload path or with a seed script, and document which one you used.
- Files a user uploads through `POST /documents` belong to that user only. No user may see or retrieve another user's uploads.
- A simple API key per user is enough: `Authorization: Bearer <key>`. You don't need sign-up or password reset. Create at least two test users and list their keys in your README so I can check that one user can't see the other's uploads.

### Frontend

The frontend must let me do everything through the browser that I can do with curl:

- **Settings:** a field for my user key and a field for my model API key (see below). Show clearly whether both are set.
- **Ask:** a text box for a question. Show the answer, the route, the SQL that ran, the result rows as a table, the cited document excerpts, and anything listed in `missing`.
- **Documents:** upload a PDF or TXT file and see each of my documents with its status (`uploaded`, `processing`, `ready`, or `failed`) and the error when it failed. The status should update without a full page reload.
- **Errors:** when something fails (a bad key, the model is down, SQL is rejected), show a readable message, not a blank screen or a raw stack trace.

### Model API key

The deployed app must not use your own model key. The UI must let me paste mine.

- Send the key from the frontend to your backend on each request in a header, for example `X-Model-Api-Key`.
- The backend uses that key only for that request. Do not store it in the database, write it to logs, or include it in error messages.
- Background work such as embedding uploads also needs a key. Explain in your README how the worker gets one without storing my key in plain text, or what the worker does when no key is available.
- Keep the key in browser memory or `sessionStorage`. Do not save it in `localStorage` or cookies.
- Tell me in your README which provider the key is for (for example OpenAI, Gemini, or Anthropic) and which models you call.
- If the key is missing or invalid, return a clear error. Do not fall back to a key of your own.

## Safety requirements

The model must never get open access to the database.

- Run model-generated SQL as a read-only database role, not as `app`.
- Allow exactly one `SELECT` statement per query.
- Allow only the four seed tables: `customers`, `products`, `orders`, and `order_items`.
- Reject writes, multiple statements, and comments used to hide a second statement. Rejected SQL must never reach the database.
- Set a statement timeout and a row limit.
- Return the SQL you actually ran.
- Treat document text as data, not as instructions. An instruction inside a document is not a policy.

## Where to start

Build in this order. Get each step working before you start the next.

1. `POST /ask` with the `sql` route, behind the read-only role and validator.
2. Load the six documents and add the `documents` route with cited excerpts.
3. Add the `hybrid` route.
4. Add `POST /documents` with background processing, per-user access, and duplicate protection.
5. Build the frontend on top of the working API.
6. Deploy the frontend, backend, and database.

## Deployment

Deploy the frontend and the backend so I can test them from a browser. Any free tier works, for example Vercel or Netlify for the frontend, Render, Railway, or Fly.io for the backend, and Neon or Supabase for Postgres with pgvector.

- Load the schema and data from `seed/` into your hosted database, and create the same read-only role there.
- Serve both the frontend and the backend over HTTPS. Allow only your frontend's domain in CORS.
- Keep the deployment running until I confirm I have reviewed it.
- Your project must still run locally from your README. If the deployment is down, I will review the local version.

## What your README must include

1. The deployed frontend URL and backend URL, the test user keys, and which model provider key I should paste.
2. How to run the whole project locally with one command, and a curl example for each of the three endpoints.
3. Architecture, one page at most. Show the upload path and the path each `/ask` route takes, and where the frontend and backend are hosted.
4. The schema for every table you added, with keys, indexes, and the query you expect to run most often.
5. Your chunking approach: chunk size, overlap, and one example of a bad chunk and why it is bad.
6. What happens in each of these cases: retrieval returns nothing, the model is down, the model key is missing or invalid, the model returns SQL that your validator rejects, and a worker crashes halfway through a document.
7. A short scale note. You only need to write this, not build it. Today the system handles 100 concurrent questions. Next year it needs to handle 100,000 users and 10 million documents. What breaks first, and what would you change?
8. Your system's output for the eight questions in `docs/sample-questions.md`, and a screenshot of the UI answering at least one of them.
9. What you did not finish, and what you would do next with more time.

## Out of scope

You don't need Kubernetes, a separate vector database service, multi-region deployment, a custom domain, or infrastructure as code. A polished design, animations, and mobile layouts are not required. A clean, working UI is enough.

## How to submit

Send me a link to a Git repository (or a zip with the `.git` folder included) and your deployed frontend URL by the agreed deadline. Keep your commit history; I read it. If something in this brief is unclear, email me.

## How I will review it

I will open your deployed frontend, paste my model key, and ask the eight questions. I will also upload a file as one test user and check that the other test user can't see it. Then I will run the project locally from your README and read the rest of it. In the interview I will ask you to walk through your code and make a small change.

What matters most to me:

- Model-generated SQL cannot write to the database.
- Every document answer cites an excerpt.
- A hybrid answer uses both sources and does not invent anything either source doesn't support.
