# Iteration 6 — Definition of Done: Context Management, Vector Store & RAG

**Git Tag:** `v0.6.0-rag`

---

## 1. Infrastructure
- [x] PostgreSQL image switched to `pgvector/pgvector:pg16` (Compose and CI).
- [x] Migration `0005_knowledge_rag.py`: `vector` extension, `knowledge_documents`, `knowledge_chunks` with an HNSW cosine index.
- [x] `alembic check` reports no drift between models and migrations on PostgreSQL.

## 2. Functionality
- [x] Sentence-aligned chunking with overlap; deterministic offline hashing embeddings (pluggable `Embedder`).
- [x] Tenant-scoped similarity search: pgvector `<=>` on PostgreSQL, exact cosine on SQLite.
- [x] Grounded answers with citations (model) or extractive answers (offline).
- [x] Budgeted lead-context builder: profile → insights & conversation memory → interactions → knowledge.
- [x] API: documents CRUD, search, ask, stats, lead context preview.

## 3. Tests
- [x] Chunking bounds and overlap, embedding determinism, search ranking and tenant scoping, cited answers, context budgeting (`tests/rag/test_rag.py`).
- [x] Follow-up drafts grounded in knowledge-base content (`tests/api/test_swarm_api.py`).

## 4. Known Limits
- The default embedder is lexical, not semantic. A model-backed `Embedder` requires re-embedding existing documents.
