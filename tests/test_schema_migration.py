# ========================================================================
#   About This File
# ========================================================================

"""
migrate_schema() under the race that actually took gunicorn down:
several workers boot at once, each against the same database, and two
of them can both see a column missing before either adds it. The
loser's ALTER TABLE used to crash the whole worker; now it's a no-op.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import db



# ========================================================================
#   A Stale Reader
# ========================================================================

class _RacingConnection:
    """
    Wraps a connection so its one PRAGMA read is already out of date
    """

    def __init__(self, conn: sqlite3.Connection, winner: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        """
        Args:
            conn (sqlite3.Connection): The connection under test, racing and expected to lose
            winner (sqlite3.Connection): A second connection that wins the race in between
            table (str): The table the race is over
            column (str): The column both connections are about to add
            definition (str): That column's type, as it appears in EXPECTED_COLUMNS

        Returns:
            None
        """

        self._conn    = conn
        self._winner  = winner
        self._table   = table
        self._column  = column
        self._pragma  = f"PRAGMA table_info({table})"
        self._fired   = False

    def execute(self, sql: str, *args):
        """
        Passes every call through, racing the winner in right after the one PRAGMA read

        Args:
            sql (str): The statement migrate_schema is about to run
            *args: Its bound parameters, if any

        Returns:
            sqlite3.Cursor: The real cursor from the wrapped connection
        """

        cursor = self._conn.execute(sql, *args)

        if not self._fired and sql.strip() == self._pragma:
            self._fired = True
            self._winner.execute(f"ALTER TABLE {self._table} ADD COLUMN {self._column} {self._column_definition()}")
            self._winner.commit()

        return cursor

    def _column_definition(self) -> str:
        """
        Looks up the column's own type string, so the race adds the real thing

        Args:
            None

        Returns:
            str: The SQL type/definition this column is declared with
        """

        return db.EXPECTED_COLUMNS[self._table][self._column]

    def commit(self) -> None:
        """
        Commits the wrapped connection

        Args:
            None

        Returns:
            None
        """

        self._conn.commit()



# ========================================================================
#   The Race
# ========================================================================

class MigrateSchemaRaceTest(unittest.TestCase):
    """
    Two workers, one database, one column neither has added yet
    """

    def setUp(self) -> None:
        """
        Builds a throwaway database with the real schema, then drops one expected column to re-create the race

        Args:
            None

        Returns:
            None
        """

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        self.db_path = path

        seed = db.connect_standalone(path)
        db.init_schema(seed)
        seed.close()

    def tearDown(self) -> None:
        """
        Removes the temporary database file after each test

        Args:
            None

        Returns:
            None
        """

        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_the_losing_worker_does_not_crash(self) -> None:
        """
        A worker whose ALTER TABLE loses the race returns cleanly, column added exactly once

        Args:
            None

        Returns:
            None
        """

        setup = db.connect_standalone(self.db_path)
        setup.execute("ALTER TABLE lists DROP COLUMN original_name")
        setup.commit()
        setup.close()

        loser  = db.connect_standalone(self.db_path)
        winner = db.connect_standalone(self.db_path)

        wrapped = _RacingConnection(loser, winner, "lists", "original_name", "TEXT")

        added = db.migrate_schema(wrapped)

        columns = {row[1] for row in loser.execute("PRAGMA table_info(lists)")}
        self.assertIn("original_name", columns)
        self.assertEqual(added, [])  # The winner already added it, so this worker added nothing

        loser.close()
        winner.close()



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()