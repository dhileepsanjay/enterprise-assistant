from app.ask import _clean_sql
from app.ingest import clean_filename
from app.sql_guard import _unique_names, validate


def test_unique_column_names():
    assert _unique_names(["id", "id", "name", "id"]) == ["id", "id_2", "name", "id_3"]


def test_clean_sql_strips_fences_then_still_validates():
    fenced = "```sql\nSELECT COUNT(*) FROM orders\n```"
    assert _clean_sql(fenced) == "SELECT COUNT(*) FROM orders"
    assert validate(_clean_sql(fenced))
    assert _clean_sql("SELECT 1") == "SELECT 1"
    assert _clean_sql(None) == ""


def test_clean_filename():
    assert clean_filename("C:\\Users\\me\\notes.txt") == "notes.txt"
    assert clean_filename("../../etc/passwd.txt") == "passwd.txt"
    assert clean_filename("bad\x00name.txt") == "badname.txt"
    assert clean_filename("") == "upload"
    long = clean_filename("a" * 500 + ".pdf")
    assert len(long) <= 200 and long.endswith(".pdf")
