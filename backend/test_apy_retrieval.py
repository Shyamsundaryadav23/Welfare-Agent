from app.core.config import get_settings
from app.database.session import get_sessionmaker
from app.models import DocumentChunk, SourceDocument
from app.retrieval.embeddings import get_embedder
from app.retrieval.store import retrieve

from sqlalchemy import select

queries = [
    "How is overdue interest calculated for delayed APY contributions?",
    "What is the frequency of APY contributions?",
    "What happens if there is insufficient balance on the contribution due date?",
    "Can a subscriber exit APY before attaining 60 years?",
    "What happens if the APY subscriber dies before age 60?",
]

db = get_sessionmaker()()

try:
    embedder = get_embedder(get_settings())

    print("Embedding model:", embedder.name)

    for query in queries:
        print("\n" + "=" * 100)
        print("QUERY:", query)

        results = retrieve(
            db,
            query,
            embedder,
            scheme_code="MYS-apy",
            k=10,
        )

        print("RESULT COUNT:", len(results))

        for i, p in enumerate(results, 1):
            chunk = db.scalar(
                select(DocumentChunk).where(
                    DocumentChunk.id == p.chunk_id
                )
            )

            doc = db.get(SourceDocument, chunk.document_id) if chunk else None

            print(f"\n[{i}]")
            print("Chunk ID:", p.chunk_id)
            print("Document ID:", doc.id if doc else None)
            print("Document hash:", doc.sha256 if doc else None)
            print("Document created:", doc.created_at if doc else None)
            print("Chunk index:", chunk.chunk_index if chunk else None)
            print("Offsets:", p.char_start, "-", p.char_end)
            print("Source:", p.source_url)
            print("Status:", p.verification_status)
            print("Content:", " ".join(p.content.split())[:300])

finally:
    db.close()
