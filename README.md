# OpsPilot

OpsPilot is a Python and FastAPI backend for a fictional retailer, Northstar Commerce. Support staff can look up orders, manage tickets and ask questions about refund, return and delivery policies. The answer API uses retrieval-augmented generation (RAG) to show the policy passages behind each claim.

**Stage 2.7 · Policy answers with citations** | [Quick start](#quick-start) · [API demo](#api-demo) · [Tests](#tests) · [Roadmap](#roadmap)

> **Can I issue an AUD 799 refund without approval?**
>
> Under the [sample approval policy](knowledge/policies/approval_policy.md), refunds above AUD 500 require management approval before execution. A pending request does not authorise payment.

This example gives a reference answer for testing. OpsPilot can explain the rule. The knowledge endpoints cannot approve or execute a refund.

## Quick start

Try semantic search locally with Python 3.12 or newer and Git. This demo reads the [policy files](knowledge/policies) directly. It needs neither PostgreSQL nor an OpenAI key. The first run downloads the embedding model.

```sh
git clone https://github.com/BushMar12/opspilot.git
cd opspilot
python -m pip install -e ".[dev,ai]"
python scripts/search_policy_documents.py
```

Enter the refund question above. Inspect the three highest-ranked passages for the approval threshold, then type `exit`. To inspect the source documents and chunks separately, run `python scripts/load_policy_documents.py` and `python scripts/chunk_policy_documents.py`.

## How policy answers work

```mermaid
flowchart TD
    A[Markdown policies and manifest] --> B[Split by section and embed changes]
    B --> C[(PostgreSQL with pgvector)]
    D[Question] --> E[Embed query with MiniLM]
    E --> F[Rank eligible passages]
    C --> F
    F --> G[Search returns passages and scores]
    F --> H{Evidence available for answer?}
    H -->|No| I[Abstain]
    H -->|Yes| J[OpenAI generates claims and quotes]
    J --> K{Valid references and exact quotes?}
    K -->|Yes| L[Return answer with source details]
    K -->|No| I
```

- **Indexing.** The ingestion service tracks document versions and content hashes. It embeds policy chunks with `sentence-transformers/all-MiniLM-L6-v2` and stores 384-dimensional vectors alongside source text and offsets.
- **Retrieval.** The search service embeds the question with the same model, filters eligible documents and ranks passages by cosine distance. Search runs without a generative model.
- **Generation.** The answer service sends selected passages and the question to OpenAI. Pydantic validates the structured response. The server resolves evidence IDs against the supplied passages and checks quoted text before returning citations.

An exact quote can still be misinterpreted. For example, a model could quote the AUD 500 threshold correctly and apply the wrong rule to an AUD 799 refund. Testing that distinction is the next milestone.

## Run the API locally

Run these steps from the repository root after installing the dependencies above.

### 1. Configure PostgreSQL

Install PostgreSQL with the pgvector extension available on the server. Create a development database named `opspilot` and a login role named `opspilot_app` with permission to create tables in its schema. In that database, run the following as a role authorised to install extensions.

```sql
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
SELECT current_database(), extversion FROM pg_extension WHERE extname = 'vector';
```

Create a local `.env` in the repository root. Replace the password and match the port to your server. Some local installations use `5433`.

```dotenv
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=opspilot
POSTGRES_USER=opspilot_app
POSTGRES_PASSWORD=replace_with_local_password
```

For live answer generation, add `OPENAI_API_KEY` and `OPENAI_MODEL` to the same file. Choose a model available to your account that supports structured outputs through the Responses API. Keep secrets out of Git. Live requests may incur charges. Use synthetic questions and policies for the demo.

### 2. Verify the database and initialise the schema

```sh
python scripts/check_database.py
```

Check the reported database, user and port before writing data. An existing shell variable such as `POSTGRES_DB` can override the value in `.env`.

**With Alembic configured**, apply the [versioned migrations](migrations/versions) and check the schema.

```sh
python -m alembic upgrade head
python -m alembic check
```

**Fresh clone without Alembic configuration:** If `alembic.ini` or `migrations/env.py` is missing, the revision scripts alone cannot run. For an empty, disposable development database only, create the current tables directly from the SQLAlchemy models instead.

```sh
python -c "from opspilot.db.database import engine; from opspilot.db.tables import Base; Base.metadata.create_all(engine)"
```

This shortcut does not record migration history or upgrade existing tables. Use a separate empty database when testing migrations. Never stamp an unverified schema to suppress a migration error.

### 3. Index policies and start FastAPI

```sh
python scripts/ingest_policy_documents.py --expected-db opspilot
python -m uvicorn opspilot.main:app --reload
```

The database name must match `--expected-db`. Repeat ingestion after editing policies. An unchanged corpus with the same embedding configuration should require no new embeddings.

Open [Swagger UI](http://127.0.0.1:8000/docs) or [the health endpoint](http://127.0.0.1:8000/health). A healthy process returns `{"status":"ok"}`. This check alone does not verify retrieval or OpenAI connectivity.

## API demo

In Swagger UI, expand **POST /knowledge/search**, select **Try it out**, paste the JSON below and select **Execute**. Then send the same body to **POST /knowledge/answer** with generation configured.

```json
{
  "query": "Can I issue an AUD 799 refund without management approval?",
  "top_k": 5
}
```

| Request | What to inspect |
| --- | --- |
| `POST /knowledge/search` | Check the ranked `results` for the approval policy, section, passage text and similarity score. |
| `POST /knowledge/answer` | Check `status`, then inspect the citations in `claims` or the abstention `reason`. Compare each quote with the source. |

Try **“How many days of annual leave do employees receive?”** The sample policies do not answer this question. The desired result is `abstained`. A specific leave entitlement would be a failure worth recording.

An abstention can return HTTP 200. A client should inspect the response body before displaying an answer. HTTP 422 indicates invalid input, 502 indicates an unusable upstream response and 503 indicates service or configuration unavailability.

### Operational endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Check that the API responds |
| GET | `/customers/{customer_id}` | Look up a customer |
| GET | `/customers/{customer_id}/orders` | List a customer's orders |
| GET | `/orders/{order_id}` | Retrieve an order |
| POST | `/support-tickets` | Create a ticket |
| GET | `/support-tickets/{ticket_id}` | Retrieve a ticket |
| POST | `/support-tickets/{ticket_id}/resolve` | Resolve a ticket |

Policy ingestion does not create customer or order records. Review [the seed script](scripts/seed_database.py) before loading sample operational data into a development database.

## Tests

```sh
python -m pytest
python -m pytest tests/test_retrieval.py tests/test_rag.py -v
```

The focused tests exercise retrieval and answer behaviour with controlled inputs, including missing evidence and invalid citations. The [PostgreSQL integration test](tests/test_retrieval_postgres.py) is opt-in. Point the application at a dedicated test database, verify it with `scripts/check_database.py`, then set `RUN_POSTGRES_TESTS=1` for the test run.

Passing tests with simulated model responses verifies application behaviour. It does not measure live model accuracy.

## Code map

| Directory | Responsibility |
| --- | --- |
| [API](src/opspilot/api) | HTTP routes and request handling |
| [Services](src/opspilot/services) | Business rules and ticket workflows |
| [Repositories](src/opspilot/repositories) | Data access and vector queries |
| [Database](src/opspilot/db) | SQLAlchemy models and sessions |
| [Knowledge](src/opspilot/knowledge) | Loading, chunking, embeddings, retrieval and answer generation |
| [Scripts](scripts) | Local demos, diagnostics and ingestion |
| [Tests](tests) | Automated checks |
| [Docs](docs) | Design notes and requirements |

## Roadmap

**Next · Stage 2.8 — RAG evaluation.** Build a labelled set of policy questions, including boundary amounts, exceptions and out-of-scope requests. Measure retrieval recall at k and mean reciprocal rank separately from answer correctness, claim support, citation validity and abstention.

**Later.** Explore tool calling, stateful agent workflows, human approval for sensitive actions, security testing, observability and cloud deployment.
