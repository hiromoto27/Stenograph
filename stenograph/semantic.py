"""On-demand local Ollama embeddings. Only cache vectors for unchanged rows."""
import heapq
import numpy as np

from .intelligence import LocalLLM

MODEL = "bge-m3"


def similar(db, query, scope=()):
    client = LocalLLM()
    try:
        tags = client.request("/api/tags", timeout=5)["models"]
        version = next(t["digest"] for t in tags if t["name"] in (MODEL, MODEL+":latest"))
    except (OSError, KeyError, StopIteration) as exc:
        raise RuntimeError("Запустите Ollama и один раз выполните в CMD: ollama pull bge-m3") from exc

    def embed(texts):
        data = client.request("/api/embed", {"model": MODEL, "input": texts, "keep_alive": "5s"})["embeddings"]
        vectors = np.asarray(data, dtype="<f4")
        if vectors.ndim != 2 or len(vectors) != len(texts) or not np.isfinite(vectors).all():
            raise ValueError("Некорректный ответ модели поиска")
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-8)

    target = embed([query])[0]
    best = []
    last = 0
    restriction = " AND d.meeting_id IN (" + ",".join("?" for _ in scope) + ")" if scope else ""
    while rows := db.rows("""SELECT d.*,v.vector FROM documents d LEFT JOIN vectors v
            ON v.doc=d.id AND v.model=? WHERE d.id>?""" + restriction + " ORDER BY d.id LIMIT 16", (version, last, *scope)):
        last = rows[-1]["id"]
        missing = [r for r in rows if r["vector"] is None]
        if missing:
            vectors = embed([f"{r['title']} {r['topic']} {r['body']}"[:6000] for r in missing])
            with db.connect() as conn:
                for r, vector in zip(missing, vectors):
                    r["vector"] = vector.tobytes()
                    conn.execute("""INSERT OR REPLACE INTO vectors SELECT id,?,? FROM documents
                        WHERE id=? AND title=? AND topic=? AND body=?""",
                        (version, r["vector"], r["id"], r["title"], r["topic"], r["body"]))
        for r in rows:
            score = float(target @ np.frombuffer(r.pop("vector"), dtype="<f4"))
            heapq.heappush(best, (score, r["id"], r))
            if len(best) > 30:
                heapq.heappop(best)
    return [r for _, _, r in sorted(best, reverse=True)]
