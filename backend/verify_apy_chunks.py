from sqlalchemy import text
from app.database.session import get_sessionmaker

db = get_sessionmaker()()

try:
    print("SOURCE DOCUMENTS:")
    columns = db.execute(text("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = 'source_documents'
        ORDER BY ordinal_position
    """)).scalars().all()

    print(columns)

    print("\nDOCUMENT CHUNK COUNTS:")
    rows = db.execute(text("""
        SELECT
            sd.id AS document_id,
            sd.title,
            COUNT(dc.id) AS chunk_count,
            MIN(dc.chunk_index) AS first_chunk,
            MAX(dc.chunk_index) AS last_chunk,
            COUNT(DISTINCT dc.field) AS indexed_fields
        FROM source_documents sd
        LEFT JOIN document_chunks dc
            ON dc.document_id = sd.id
        GROUP BY sd.id, sd.title
        ORDER BY sd.title
    """)).mappings().all()

    for row in rows:
        print(dict(row))

finally:
    db.close()
