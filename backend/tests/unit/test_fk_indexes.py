"""Every foreign-key column is the leading column of some index (P0-11)."""
from app.models import Base


def test_every_foreign_key_is_indexed():
    missing = []
    for table in Base.metadata.sorted_tables:
        leading = {list(index.columns)[0].name for index in table.indexes if index.columns}
        leading |= {column.name for column in table.columns if column.index or column.unique}
        leading |= {list(c.columns)[0].name for c in table.constraints if c.__class__.__name__ == "UniqueConstraint" and len(c.columns)}
        primary_key = [column.name for column in table.primary_key.columns]
        leading |= set(primary_key[:1])
        missing += [f"{table.name}.{fk.parent.name}" for fk in table.foreign_keys if fk.parent.name not in leading]
    assert not missing, f"unindexed foreign keys: {missing}"
