"""The three packages that fill the warehouse. `make ssis` writes them to ssis/, and a test fails if those are older."""

from opslab import lab
from opslab.dtsx import Package

FOLDER = lab.ROOT / "ssis"
# Encrypted, but nobody checks whose certificate it is. Integration Services on Linux knows the authorities that came
# with it and has no way to add one, unlike the engine. With a certificate from a public authority, set this to False.
#
# The program's name is what an administrator sees when he looks for who is keeping the server busy.
CONNECTION = (
    "Data Source={server};Initial Catalog={database};Provider=SQLNCLI11.1;Auto Translate=False;"
    "Use Encryption for Data=True;Trust Server Certificate=True;Application Name=warehouse load;"
)
CONNECTIONS = {
    # The listener leads to the primary, or with a read-only intent to one of the others.
    "Primary": CONNECTION.format(server=lab.LISTENER.name, database="trade"),
    "Replica": CONNECTION.format(server=lab.LISTENER.name, database="trade") + "Application Intent=ReadOnly;",
    "Warehouse": CONNECTION.format(server=lab.RECOVERY.name, database="dwh"),
}
# A package has its connections without a login. Beside it there is a configuration with one, and Ansible puts the
# password in when it copies that to the server.
LOGIN = "User ID=etl;Password={{ passwords.etl | e }};"
PRICES_FILE = "C:\\srv\\etl\\work\\prices.csv"


def dimensions() -> Package:
    package = Package("Dimensions", "Copies items, shops and customers from the trade system")
    for name in ("Replica", "Warehouse"):
        package.database(name, CONNECTIONS[name])
    names = ("Items", "Shops", "Customers")
    for name in ("RunId", *names):
        package.variable(name, "int", "0")
    package.sql("Begin", "Warehouse", "EXEC etl.StartRun @Package = 'Dimensions'", results=("RunId",))

    flow = package.flow("Copy the lists")
    lists = {
        "Items": ("_Reference10", "Item", {"Article": ("nvarchar(25)", "_Fld11")}),
        "Shops": ("_Reference25", "Shop", {}),
        "Customers": ("_Reference20", "Customer", {}),
    }
    for name, (source, target, more) in lists.items():
        columns = {
            "Ref": "binary(16)", "Code": "nvarchar(11)", "Name": "nvarchar(100)", "IsDeleted": "bit",
            **{column: kind for column, (kind, _) in more.items()},
        }  # fmt: skip
        extra = "".join(f", {field} AS {column}" for column, (_, field) in more.items())
        rows = flow.query(
            f"{name} in the trade system",
            "Replica",
            f"SELECT _IDRRef AS Ref, _Code AS Code, _Description AS Name, CONVERT(bit, _Marked) AS IsDeleted{extra}"
            f" FROM dbo.{source}",
            columns,
        )
        rows = flow.count(f"Count {name.lower()}", rows, name)
        flow.write(
            f"Staging for {name.lower()}",
            rows,
            "Warehouse",
            f"[stage].[{target}]",
            {column: column for column in columns},
        )

    package.sql(
        "Put them in place",
        "Warehouse",
        "DECLARE @Rows bigint = ? + ? + ?; EXEC etl.PutDimensions @RunId = ?, @RowsRead = @Rows",
        parameters=[*((name, "int") for name in names), ("RunId", "int")],
    )
    return package


def sales() -> Package:
    package = Package("Sales", "Copies the sales that are new or were changed since the last run")
    package.database("Primary", CONNECTIONS["Primary"])
    # The wait and the query after it have to be on the same replica.
    package.database("Replica", CONNECTIONS["Replica"], keep_open=True)
    package.database("Warehouse", CONNECTIONS["Warehouse"])
    package.variable("RunId", "int", "0")
    package.variable("RowsRead", "int", "0")
    package.variable("FromVersion", "bigint", "0")
    package.variable("UpToVersion", "bigint", "0")
    package.variable("SourceFork", "string")

    package.sql("Begin", "Warehouse", "EXEC etl.StartRun @Package = 'Sales'", results=("RunId",))
    # Below this number no transaction is open any more. A number read off the table itself would skip a sale that got
    # its number first and was committed last.
    package.sql(
        "Ask how far it is safe to read",
        "Primary",
        "SELECT CONVERT(bigint, MIN_ACTIVE_ROWVERSION()) AS UpToVersion,"
        " CONVERT(nvarchar(36), recovery_fork_guid) AS SourceFork"
        " FROM sys.database_recovery_status WHERE database_id = DB_ID()",
        results=("UpToVersion", "SourceFork"),
    )
    package.sql(
        "Find where to go on",
        "Warehouse",
        "EXEC etl.FindStart @RunId = ?, @SourceFork = ?",
        results=("FromVersion",),
        parameters=[("RunId", "int"), ("SourceFork", "string")],
    )
    package.sql(
        "Wait until the replica has all of that", "Replica", "EXEC dba.ops.WaitForReplica @DatabaseName = N'trade'"
    )

    flow = package.flow("Copy sales")
    columns = {
        "DocumentRef": "binary(16)", "IsPosted": "bit", "Period": "datetime2(0)", "ShopRef": "binary(16)",
        "CustomerRef": "binary(16)", "LineNumber": "int", "ItemRef": "binary(16)", "Quantity": "numeric(15, 3)",
        "Amount": "numeric(15, 2)",
    }  # fmt: skip
    rows = flow.query(
        "Changed sales",
        "Replica",
        "SELECT D._IDRRef AS DocumentRef, CONVERT(bit, IIF(D._Posted = 0x01 AND D._Marked = 0x00, 1, 0)) AS IsPosted,"
        " D._Date_Time AS Period, D._Fld41RRef AS ShopRef, D._Fld42RRef AS CustomerRef,"
        " CONVERT(int, L._LineNo45) AS LineNumber, L._Fld46RRef AS ItemRef, L._Fld47 AS Quantity, L._Fld49 AS Amount"
        " FROM dbo._Document40 AS D LEFT JOIN dbo._Document40_VT44 AS L ON L._Document40_IDRRef = D._IDRRef"
        " WHERE D._Version >= CONVERT(binary(8), CONVERT(bigint, ?))"
        " AND D._Version < CONVERT(binary(8), CONVERT(bigint, ?))",
        columns,
        parameters=("FromVersion", "UpToVersion"),
    )
    # The trade system keeps its dates 2000 years ahead.
    rows = flow.derive(
        "The real date", rows, {"SoldAt": ("datetime2(0)", '(DT_DBTIMESTAMP2,0)DATEADD("yyyy",-2000,[Period])')}
    )
    rows = flow.count("Count rows", rows, "RowsRead")
    target = [column for column in columns if column != "Period"] + ["SoldAt"]
    flow.write("Staging for sales", rows, "Warehouse", "[stage].[Sale]", {column: column for column in target})

    package.sql(
        "Put them in place",
        "Warehouse",
        "EXEC etl.PutSales @RunId = ?, @UpToVersion = ?, @RowsRead = ?",
        parameters=[("RunId", "int"), ("UpToVersion", "bigint"), ("RowsRead", "int")],
    )
    return package


def supplier_prices() -> Package:
    package = Package("SupplierPrices", "Reads a supplier's price list and keeps aside the lines that make no sense")
    package.database("Warehouse", CONNECTIONS["Warehouse"])
    columns = {"Article": "nvarchar(25)", "Name": "nvarchar(200)", "Price": "numeric(15, 2)", "ValidFrom": "date"}
    package.flat_file("Price list", PRICES_FILE, columns)
    package.variable("FileName", "string", "prices.csv")
    for name in ("RunId", "GoodRows", "BadRows"):
        package.variable(name, "int", "0")
    package.sql(
        "Begin",
        "Warehouse",
        "EXEC etl.StartRun @Package = 'SupplierPrices', @FileName = ?",
        results=("RunId",),
        parameters=[("FileName", "string")],
    )

    flow = package.flow("Read the file")
    good, bad = flow.file("Price list of a supplier", "Price list", columns)
    good = flow.count("Count good lines", good, "GoodRows")
    flow.write(
        "Staging for prices", good, "Warehouse", "[stage].[SupplierPrice]", {column: column for column in columns}
    )
    bad = flow.count("Count bad lines", bad, "BadRows")
    flow.write(
        "Staging for bad lines",
        bad,
        "Warehouse",
        "[stage].[RejectedLine]",
        {"Line": "Flat File Source Error Output Column", "ErrorCode": "ErrorCode", "ErrorColumn": "ErrorColumn"},
    )

    package.sql(
        "Put them in place",
        "Warehouse",
        "DECLARE @Rows bigint = ? + ?; EXEC etl.PutSupplierPrices @RunId = ?, @RowsRead = @Rows",
        parameters=[("GoodRows", "int"), ("BadRows", "int"), ("RunId", "int")],
    )
    return package


PACKAGES = (dimensions, sales, supplier_prices)


def build() -> dict[str, str]:
    """File name to content."""
    files = {}
    for package in (make() for make in PACKAGES):
        files[f"{package.name}.dtsx"] = package.xml()
        files[f"{package.name}.dtsConfig.j2"] = package.configuration(LOGIN)
    return files


def write_all() -> list[str]:
    """Writes the packages that differ from what is there. Returns their names."""
    FOLDER.mkdir(exist_ok=True)
    changed = []
    for name, content in build().items():
        path = FOLDER / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
            changed.append(name)
    return changed
