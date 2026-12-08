"""Test-only SQL reads of the state tables, to check what the code wrote.

Production code never builds SQL strings: it goes through Store and the Core tables. These helpers run
a query on the store's own engine, so a test sees the same database the code wrote to.
"""

from typing import Any


class Row(tuple):
    """A result row: by position like a tuple, and by column name."""

    names: tuple[str, ...] = ()

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            return tuple.__getitem__(self, self.names.index(key))
        return tuple.__getitem__(self, key)


class Rows(list):  # type: ignore[type-arg]
    def fetchall(self) -> list[Row]:
        return list(self)

    def fetchone(self) -> Any:
        return self[0] if self else None


def raw(store: Any, sql: str, params: Any = ()) -> Rows:
    """Run `sql` (qmark parameters) on the store's database and return its rows."""
    with store.db.transaction() as tx:
        result = tx._db.call(tx._conn.exec_driver_sql(sql, tuple(params)))
        out = Rows()
        if not result.returns_rows:
            return out
        names = tuple(result.keys())
        for values in result.all():
            row = Row(values)
            row.names = names
            out.append(row)
    return out
