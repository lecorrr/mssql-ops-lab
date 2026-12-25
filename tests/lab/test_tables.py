"""What holds for every table in the lab's own databases. The catalog knows it, whoever has made the table.

Not for `trade`: those tables are as the platform makes them.
"""

import pytest

from opslab import lab, sql

AGAINST_THE_RULES = """
SELECT CONCAT(OBJECT_NAME(K.parent_object_id), '.', K.name) AS place, 'a foreign key without an index' AS wrong
FROM sys.foreign_keys AS K
INNER JOIN sys.foreign_key_columns AS C ON C.constraint_object_id = K.object_id AND C.constraint_column_id = 1
WHERE NOT EXISTS
(
    SELECT 1 FROM sys.index_columns AS I
    INNER JOIN sys.indexes AS X ON X.object_id = I.object_id AND X.index_id = I.index_id AND X.has_filter = 0
    WHERE I.object_id = K.parent_object_id AND I.column_id = C.parent_column_id AND I.key_ordinal = 1
)
UNION ALL
SELECT CONCAT(T.name, '.', N.name), 'a rule without a name of its own'
FROM
(
    SELECT parent_object_id, name, is_system_named FROM sys.key_constraints
    UNION ALL SELECT parent_object_id, name, is_system_named FROM sys.check_constraints
    UNION ALL SELECT parent_object_id, name, is_system_named FROM sys.default_constraints
    UNION ALL SELECT parent_object_id, name, is_system_named FROM sys.foreign_keys
) AS N
INNER JOIN sys.tables AS T ON T.object_id = N.parent_object_id
WHERE N.is_system_named = 1 AND T.is_ms_shipped = 0 AND T.name <> 'flyway_schema_history'
UNION ALL
SELECT CONCAT(T.name, '.', C.name), CONCAT('of the type ', Y.name)
FROM sys.columns AS C
INNER JOIN sys.tables AS T ON T.object_id = C.object_id
INNER JOIN sys.types AS Y ON Y.user_type_id = C.user_type_id
WHERE T.is_ms_shipped = 0 AND T.name <> 'flyway_schema_history'
    AND (
        Y.name IN ('datetime', 'smalldatetime', 'float', 'real', 'money', 'smallmoney', 'text', 'ntext', 'image')
        OR (Y.name IN ('char', 'nchar') AND COLUMNPROPERTY(C.object_id, C.name, 'charmaxlen') > 1)
    )
ORDER BY 2, 1
"""

# Nobody deletes a status or asks for everything that has one. An index would only make each change slower.
WITHOUT_AN_INDEX = {"AllowedStep.FK_AllowedStep_To", "RepairOrder.FK_RepairOrder_Status"}


@pytest.mark.parametrize(
    ("server", "database"),
    [
        (lab.LISTENER.name, "dba"),
        (lab.LISTENER.name, "service"),
        (lab.RECOVERY.name, "dwh"),
        (lab.RECOVERY.name, "web"),
    ],
)
def test_rules_have_names_foreign_keys_an_index_and_columns_the_right_type(server: str, database: str) -> None:
    """A name shows up in the error message and in the next migration. The wrong types round, or fill up with blanks."""
    with sql.connect(server, database) as session:
        found = session.rows(AGAINST_THE_RULES)
    assert [row for row in found if row["place"] not in WITHOUT_AN_INDEX] == []
