from sqlalchemy import text
from app.database.session import get_sessionmaker

db = get_sessionmaker()()

try:
    print("=== APY OFFICIAL SOURCE DOCUMENTS ===")

    docs = db.execute(text("""
        SELECT
            sd.id,
            sd.source_id,
            sd.title,
            sd.sha256,
            sd.char_count,
            sd.extraction_method,
            sd.created_at,
            COUNT(dc.id) AS chunk_count
        FROM source_documents sd
        LEFT JOIN document_chunks dc
            ON dc.document_id = sd.id
        WHERE sd.title ILIKE '%Atal Pension Yojana%'
          AND sd.title ILIKE '%official source%'
        GROUP BY sd.id
        ORDER BY sd.created_at
    """)).mappings().all()

    for doc in docs:
        print("\nDOCUMENT:")
        for key, value in doc.items():
            print(f"  {key}: {value}")

    print("\n=== LATEST 83-CHUNK DOCUMENT ===")

    target_id = "4e46ca6d-9ff0-4d65-8e4f-c570754c9e09"

    chunks = db.execute(text("""
        SELECT
            chunk_index,
            char_start,
            char_end,
            LENGTH(content) AS content_length,
            content
        FROM document_chunks
        WHERE document_id = CAST(:doc_id AS uuid)
        ORDER BY chunk_index
    """), {"doc_id": target_id}).mappings().all()

    print("Total chunks:", len(chunks))

    for chunk in chunks:
        preview = " ".join(chunk["content"].split())[:180]
        print(
            f"\n[{chunk['chunk_index']:02}] "
            f"offset={chunk['char_start']}-{chunk['char_end']} "
            f"length={chunk['content_length']}"
        )
        print(preview)

    print("\n=== SOURCE_ID FOREIGN KEY TARGET ===")

    relations = db.execute(text("""
        SELECT
            ccu.table_name,
            ccu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.constraint_schema = kcu.constraint_schema
        JOIN information_schema.constraint_column_usage ccu
          ON tc.constraint_name = ccu.constraint_name
         AND tc.constraint_schema = ccu.constraint_schema
        WHERE tc.table_name = 'source_documents'
          AND kcu.column_name = 'source_id'
          AND tc.constraint_type = 'FOREIGN KEY'
    """)).all()

    print(relations)

finally:
    db.close()
