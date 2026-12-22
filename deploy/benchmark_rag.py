"""Repeatable indexing, concurrent retrieval and vector-only HNSW probes on a disposable DB."""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys
from threading import Barrier
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

QUESTION = "试用期员工的借阅期限是多久？"
MATCH = "试用期员工的借阅期限为 28 天。"
FILLER = ("各部门每季度定期核对库存信息并整理采购记录，申请时请向综合服务部门提交登记资料。" * 12)[:400]
VECTOR = [1.0] + [0.0] * 1023


def measure():
    from sqlalchemy import event, text
    from sqlalchemy.orm import Session

    from app.db.session import get_engine
    from app.models import Document, DocumentChunk, KnowledgeBase, User
    from app.schemas.rag import Question
    from app.services import model_client, rag_service

    engine = get_engine()
    if engine.url.host != "127.0.0.1":
        raise RuntimeError("Expected the local test database")
    owner, base = uuid4(), uuid4()
    with Session(engine) as db:
        db.add(User(id=owner, email="probe@example.com", hashed_password="disabled", is_active=False))
        db.flush()
        db.add(KnowledgeBase(id=base, owner_id=owner, name="Synthetic"))
        db.commit()

    def document(db, size):
        doc = uuid4()
        db.add(Document(id=doc, knowledge_base_id=base, filename="sample.txt", size_bytes=size * 1200,
                        status="ready", page_count=size, chunk_count=size))
        db.flush()
        return doc

    # Isolate DB work from model latency. Count statements, including eligibility checks.
    with Session(engine) as db:
        doc = document(db, 48)
        db.add_all(DocumentChunk(document_id=doc, page_number=i + 1, chunk_index=i,
                                 content=FILLER[:100] + str(i)) for i in range(48))
        db.commit()
        statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement.split()[0])

        event.listen(engine, "before_cursor_execute", record)
        try:
            with patch.object(model_client, "embed", side_effect=lambda items: [VECTOR] * len(items)) as embed:
                start = perf_counter()
                result = rag_service.index_chunks(db, owner, base)
                assert result.indexed == 48 and result.remaining == 0
                print("index 48: batches", embed.call_count, "SQL", len(statements),
                      "ms", round(1000 * (perf_counter() - start), 1), flush=True)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        # Force two real transactions to finish inference on the same pending row.
        db.execute(text("UPDATE document_chunks SET embedding = NULL WHERE document_id=:id AND chunk_index=0"),
                   {"id": doc})
        db.commit()
        barrier = Barrier(2)

        def concurrent_embed(items):
            assert len(items) == 1
            barrier.wait(timeout=10)
            return [VECTOR]

        def index(_):
            with Session(engine) as session:
                return rag_service.index_chunks(session, owner, base).indexed

        with patch.object(model_client, "embed", concurrent_embed), ThreadPoolExecutor(max_workers=2) as pool:
            counts = sorted(pool.map(index, range(2)))
            assert counts == [0, 1]
            print("concurrent writes for one pending chunk:", counts, flush=True)
        db.delete(db.get(Document, doc))
        db.commit()

    def search(_):
        start = perf_counter()
        with Session(engine) as db:
            rows = rag_service.search(db, owner, base, Question(question=QUESTION))
        elapsed = (perf_counter() - start) * 1000
        assert len(rows) == 4 and MATCH in rows[0].text
        return elapsed, [row.chunk_id for row in rows]

    def explain_search(db):
        statements = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append((statement, parameters))

        event.listen(engine, "before_cursor_execute", capture)
        try:
            search(0)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        sql, params = statements[-1]
        result = db.connection().exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params)
        plan = result.scalar_one()[0]["Plan"]
        print("search SQL", len(statements), "ranking shared hits", plan["Shared Hit Blocks"],
              "temp blocks written", plan["Temp Written Blocks"], flush=True)
        db.commit()

    # Each document has one exact hit with deliberately weak cosine similarity.
    with Session(engine) as db:
        db.connection().exec_driver_sql("SELECT setseed(0.12345)")
        previous = 0
        for count in (100, 1000, 10000):
            for _ in range((count - previous) // 100):
                db.execute(text("""
                    INSERT INTO document_chunks (id,document_id,chunk_index,page_number,content,embedding,embedding_space)
                    SELECT gen_random_uuid(), :doc, n, n+1,
                           (CASE WHEN n=0 THEN :match ELSE '' END) || :filler || n,
                           (ARRAY[CASE WHEN n%10=1 THEN 0.8 ELSE 0.3 END::real]
                            || ARRAY(SELECT (random()-0.5)::real*0.05 FROM generate_series(1,1023)
                                     WHERE n>=0))::vector, :space
                    FROM generate_series(0,99) n
                """), {"doc": document(db, 100), "match": MATCH, "filler": FILLER,
                       "space": model_client.embedding_space()})
            previous = count
            db.connection().exec_driver_sql("ANALYZE document_chunks")
            db.commit()
            with patch.object(model_client, "embed", lambda items: [VECTOR] * len(items)):
                if count == 10000:
                    explain_search(db)
                for clients in (1, 4):
                    with ThreadPoolExecutor(max_workers=clients) as pool:
                        warm = list(pool.map(search, range(clients)))
                        started = perf_counter()
                        rows = list(pool.map(search, range(20 * clients)))
                        elapsed = perf_counter() - started
                    assert all(ids == warm[0][1] for _, ids in rows)
                    samples = sorted(row[0] for row in rows)
                    print(count, "clients", clients, "median_ms", round(median(samples), 1),
                          "p95_ms", round(samples[ceil(.95 * len(samples)) - 1], 1),
                          "requests/s", round(len(rows) / elapsed, 2), flush=True)

        # This index lives only in the test container. A vector-only limit can
        # drop the exact match before the hybrid ranker even sees it.
        db.connection().exec_driver_sql("SET LOCAL max_parallel_maintenance_workers=0")
        started = perf_counter()
        db.connection().exec_driver_sql("CREATE INDEX probe_hnsw ON document_chunks USING hnsw "
                           "((embedding::vector(1024)) vector_cosine_ops)")
        print("HNSW build_s", round(perf_counter() - started, 2), "bytes",
              db.scalar(text("SELECT pg_relation_size('probe_hnsw')")), flush=True)
        db.connection().exec_driver_sql("SET LOCAL hnsw.ef_search=100")
        query = ("SELECT content FROM document_chunks ORDER BY embedding::vector(1024) "
                 "<=> CAST(:query AS vector(1024)) LIMIT 64")
        params = {"query": str(VECTOR)}

        def uses_index():
            return any("probe_hnsw" in line for line in db.scalars(text("EXPLAIN " + query), params))

        print("Planner selected HNSW:", uses_index(), flush=True)
        # Force the comparison only in this disposable transaction.
        db.connection().exec_driver_sql("SET LOCAL enable_seqscan=off")
        assert uses_index()
        samples = []
        for _ in range(7):
            start = perf_counter()
            rows = db.scalars(text(query), params).all()
            samples.append((perf_counter() - start) * 1000)
        assert rows
        print("vector-only candidates", len(rows), "include exact quote", any(MATCH in s for s in rows),
              "median_ms", round(median(samples[1:]), 1))
        db.rollback()


if __name__ == "__main__":
    from test_backend import isolated_backend

    with isolated_backend() as (work, env):
        # Use the temporary copy of app and its isolated settings.
        (work / "backend" / "probe.py").write_bytes(Path(__file__).read_bytes())
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-c",
                        "from probe import measure; measure()"],
                       env=env, cwd=work / "backend", check=True)
