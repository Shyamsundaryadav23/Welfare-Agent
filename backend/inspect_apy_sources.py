from sqlalchemy import text
from app.database.session import get_sessionmaker

db = get_sessionmaker()()

try:
    print("SCHEME_SOURCES COLUMNS:")
    cols = db.execute(text("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = 'scheme_sources'
        ORDER BY ordinal_position
    """)).scalars().all()
    print(cols)

    print("\nAPY SOURCE RECORDS:")
    rows = db.execute(text("""
        SELECT *
        FROM scheme_sources
        WHERE id IN (
            '5d8132e0-be76-48d0-a171-9f0d1bd15256',
            '2d5d4121-b977-4761-be8a-4c7cecdd85b3'
        )
    """)).mappings().all()

    for row in rows:
        print(dict(row))

finally:
    db.close()
