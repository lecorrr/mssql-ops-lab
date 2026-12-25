"""Builds packages of SQL Server Integration Services (.dtsx) from short descriptions.

The designer for packages needs Visual Studio on Windows. A .dtsx file is XML, and most of it repeats what the designer
knows already: every column is named in the source, again in the metadata, and again in each component that uses it.
This module writes that part, so that ssis.py only says what a package does. It knows the few components that are used
here.
"""

import re
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

DTS = "www.microsoft.com/SqlServer/Dts"
SQL_TASK = "www.microsoft.com/sqlserver/dts/tasks/sqltask"
ET.register_namespace("DTS", DTS)
ET.register_namespace("SQLTask", SQL_TASK)

IDS = uuid.UUID("5b0f7d0e-0f5d-4c62-9a55-6d6f9c0a7f11")
# The first ANSI code page of a Ukrainian Windows. Only text that is not Unicode uses it.
CODE_PAGE = "1251"
# In a flat file's column a type is a number, in a data flow it is a name.
FLAT_FILE_TYPES = {"wstr": "130", "i4": "3", "numeric": "131", "dbDate": "133"}
VARIABLE_TYPES = {"int": "3", "bigint": "20", "string": "8"}
PARAMETER_TYPES = {"int": "3", "bigint": "20", "string": "130"}
CONTACT = "{};Microsoft Corporation; Microsoft SQL Server; (C) Microsoft Corporation; All Rights Reserved; http://www.microsoft.com/sql/support;{}"


def identity(*parts: str) -> str:
    """The same name gives the same GUID, so building a package twice gives the same file."""
    return "{" + str(uuid.uuid5(IDS, "|".join(parts))).upper() + "}"


def data_type(name: str) -> dict[str, str]:
    """What a SQL type is called in a data flow."""
    match = re.fullmatch(r"(\w+)(?:\((\d+)(?:, ?(\d+))?\))?", name)
    if not match:
        raise ValueError(f"Not a type: {name}")
    kind, size, scale = match.groups()
    plain = {"int": "i4", "bigint": "i8", "bit": "bool", "date": "dbDate"}
    if kind in plain:
        return {"dataType": plain[kind]}
    if kind == "text":
        return {"dataType": "text", "codePage": CODE_PAGE}
    if size is None:
        raise ValueError(f"{name} needs a size")
    if kind == "nvarchar":
        return {"dataType": "wstr", "length": size}
    if kind == "binary":
        return {"dataType": "bytes", "length": size}
    if kind == "datetime2":
        return {"dataType": "dbTimeStamp2", "scale": size}
    if kind == "numeric":
        return {"dataType": "numeric", "precision": size, "scale": scale or "0"}
    raise ValueError(f"No package here needs the type {name} so far")


def _cached(name: str) -> dict[str, str]:
    return {f"cached{key[0].upper()}{key[1:]}": value for key, value in data_type(name).items()}


def _add(parent: ET.Element, tag: str, **attributes: str) -> ET.Element:
    """For attributes with plain names. Those of a namespace come as a dictionary, straight to ET.SubElement."""
    return ET.SubElement(parent, tag, attributes)


def _dts(parent: ET.Element | None, tag: str, **attributes: str | None) -> ET.Element:
    named = {f"{{{DTS}}}{key}": value for key, value in attributes.items() if value is not None}
    if parent is None:
        return ET.Element(f"{{{DTS}}}{tag}", named)
    return ET.SubElement(parent, f"{{{DTS}}}{tag}", named)


@dataclass(frozen=True)
class Column:
    type: str
    lineage: str


@dataclass(frozen=True)
class Stream:
    """Rows on their way from one component to the next: where they come out, and what is known about each column."""

    output: str
    columns: Mapping[str, Column]


class Package:
    def __init__(self, name: str, description: str) -> None:
        self.name = name
        self.description = description
        self._connections = _dts(None, "ConnectionManagers")
        self._variables = _dts(None, "Variables")
        self._executables = _dts(None, "Executables")
        self._constraints = _dts(None, "PrecedenceConstraints")
        self._steps: list[str] = []
        self._databases: dict[str, str] = {}

    def database(self, name: str, text: str, *, keep_open: bool = False) -> None:
        """keep_open: all steps use one and the same connection, and with it one and the same server."""
        self._databases[name] = text
        manager = _dts(
            self._connections, "ConnectionManager", refId=f"Package.ConnectionManagers[{name}]", CreationName="OLEDB",
            DTSID=identity(self.name, "connection", name), ObjectName=name,
        )  # fmt: skip
        data = _dts(manager, "ObjectData")
        settings = _dts(data, "ConnectionManager", ConnectionString=text)
        if keep_open:
            settings.set(f"{{{DTS}}}Retain", "True")

    def flat_file(self, name: str, path: str, columns: Mapping[str, str], *, delimiter: str = ";") -> None:
        """A text file with a header line. A column that cannot be read as its type is the business of the source."""
        manager = _dts(
            self._connections, "ConnectionManager", refId=f"Package.ConnectionManagers[{name}]",
            CreationName="FLATFILE", DTSID=identity(self.name, "connection", name), ObjectName=name,
        )  # fmt: skip
        file = _dts(
            _dts(manager, "ObjectData"), "ConnectionManager", Format="Delimited", LocaleID="1058",
            HeaderRowDelimiter="_x000D__x000A_", ColumnNamesInFirstDataRow="True", RowDelimiter="",
            TextQualifier="_x0022_", CodePage=CODE_PAGE, ConnectionString=path,
        )  # fmt: skip
        listed = _dts(file, "FlatFileColumns")
        for position, (column, kind) in enumerate(columns.items(), 1):
            known = data_type(kind)
            end = "\r\n" if position == len(columns) else delimiter
            _dts(
                listed, "FlatFileColumn", ColumnType="Delimited", TextQualified="True", ObjectName=column,
                CreationName="", ColumnDelimiter="".join(f"_x{ord(character):04X}_" for character in end),
                MaximumWidth=known.get("length"), DataType=FLAT_FILE_TYPES[known["dataType"]],
                DataPrecision=known.get("precision"), DataScale=known.get("scale"),
                DTSID=identity(self.name, "file column", name, column),
            )  # fmt: skip

    def variable(self, name: str, kind: str, value: str = "") -> None:
        variable = _dts(
            self._variables, "Variable", CreationName="", DTSID=identity(self.name, "variable", name),
            IncludeInDebugDump="2345", Namespace="User", ObjectName=name,
        )  # fmt: skip
        content = _dts(variable, "VariableValue", DataType=VARIABLE_TYPES[kind])
        content.text = value

    def sql(
        self,
        name: str,
        connection: str,
        statement: str,
        *,
        results: Sequence[str] = (),
        parameters: Sequence[tuple[str, str]] = (),
    ) -> None:
        """results: the variables that get the only row's columns. parameters: a variable and its type for each ?"""
        attributes = {
            f"{{{SQL_TASK}}}Connection": identity(self.name, "connection", connection),
            f"{{{SQL_TASK}}}SqlStatementSource": statement,
        }
        if results:
            attributes[f"{{{SQL_TASK}}}ResultType"] = "ResultSetType_SingleRow"
        task = ET.SubElement(self._step(name, "Microsoft.ExecuteSQLTask"), f"{{{SQL_TASK}}}SqlTaskData", attributes)
        for number, variable in enumerate(results):
            names = {"ResultName": str(number), "DtsVariableName": f"User::{variable}"}
            ET.SubElement(
                task, f"{{{SQL_TASK}}}ResultBinding", {f"{{{SQL_TASK}}}{key}": value for key, value in names.items()}
            )
        for number, (variable, kind) in enumerate(parameters):
            names = {
                "ParameterName": str(number),
                "DtsVariableName": f"User::{variable}",
                "ParameterDirection": "Input",
                "DataType": PARAMETER_TYPES[kind],
                "ParameterSize": "-1",
            }
            ET.SubElement(
                task, f"{{{SQL_TASK}}}ParameterBinding", {f"{{{SQL_TASK}}}{key}": value for key, value in names.items()}
            )

    def flow(self, name: str) -> "Flow":
        return Flow(self, name, self._step(name, "Microsoft.Pipeline"))

    def _step(self, name: str, kind: str) -> ET.Element:
        """Steps run one after the other. If one fails the package ends there and the ones after it do not run."""
        reference = f"Package\\{name}"
        step = _dts(
            self._executables, "Executable", refId=reference, CreationName=kind, ExecutableType=kind, ObjectName=name,
            Description=name, DTSID=identity(self.name, "step", name), LocaleID="-1",
        )  # fmt: skip
        _dts(step, "Variables")
        if self._steps:
            before = self._steps[-1]
            label = f"Constraint {len(self._steps)}"
            _dts(
                self._constraints, "PrecedenceConstraint", refId=f"Package.PrecedenceConstraints[{label}]",
                CreationName="", DTSID=identity(self.name, "constraint", before, name), From=f"Package\\{before}",
                To=reference, LogicalAnd="True", ObjectName=label,
            )  # fmt: skip
        self._steps.append(name)
        return _dts(step, "ObjectData")

    def configuration(self, login: str) -> str:
        """A .dtsConfig file, which gives the connections what is not for everybody to read."""
        top = ET.Element("DTSConfiguration")
        for name, text in self._databases.items():
            path = f"\\Package.Connections[{name}].Properties[ConnectionString]"
            item = _add(top, "Configuration", ConfiguredType="Property", Path=path, ValueType="String")
            _add(item, "ConfiguredValue").text = text + login
        ET.indent(top)
        return '<?xml version="1.0"?>\n' + ET.tostring(top, encoding="unicode") + "\n"

    def xml(self) -> str:
        top = _dts(
            None, "Executable", refId="Package", CreationName="Microsoft.Package", ExecutableType="Microsoft.Package",
            ObjectName=self.name, Description=self.description, DTSID=identity(self.name, "package"),
            VersionGUID=identity(self.name, "version"), VersionBuild="1", LocaleID="1033", PackageType="5",
            ProtectionLevel="0", LastModifiedProductVersion="16.0.4215.2",
        )  # fmt: skip
        _dts(top, "Property", Name="PackageFormatVersion").text = "8"
        top.extend([self._connections, self._variables, self._executables, self._constraints])
        ET.indent(top)
        return '<?xml version="1.0"?>\n' + ET.tostring(top, encoding="unicode") + "\n"


class Flow:
    """A data flow. Every method adds one component and returns what comes out of it."""

    def __init__(self, package: Package, name: str, data: ET.Element) -> None:
        self._package = package
        self._reference = f"Package\\{name}"
        pipeline = _add(data, "pipeline", version="1")
        self._components = _add(pipeline, "components")
        self._paths = _add(pipeline, "paths")

    def query(
        self, name: str, connection: str, statement: str, columns: Mapping[str, str], parameters: Sequence[str] = ()
    ) -> Stream:
        """Rows of a query. parameters: a variable for each ? in it."""
        component, reference = self._component(name, "Microsoft.OLEDBSource", "OLE DB Source", 7)
        mapping = "".join(
            f'"{number}:Input",{identity(self._package.name, "variable", variable)};'
            for number, variable in enumerate(parameters)
        )
        _properties(
            component,
            ("CommandTimeout", "System.Int32", "0"),
            ("OpenRowset", "System.String", ""),
            ("OpenRowsetVariable", "System.String", ""),
            ("SqlCommand", "System.String", statement),
            ("SqlCommandVariable", "System.String", ""),
            ("DefaultCodePage", "System.Int32", CODE_PAGE),
            ("AlwaysUseDefaultCodePage", "System.Boolean", "false"),
            ("AccessMode", "System.Int32", "2"),
            ("ParameterMapping", "System.String", mapping),
        )
        _connection(component, reference, "OleDbConnection", connection)
        outputs = _add(component, "outputs")
        main = _source_output(outputs, f"{reference}.Outputs[OLE DB Source Output]", columns, "FailComponent")
        broken = f"{reference}.Outputs[OLE DB Source Error Output]"
        error = _add(outputs, "output", refId=broken, isErrorOut="true", name="OLE DB Source Error Output")
        listed = _add(error, "outputColumns")
        for column, kind in columns.items():
            own = f"{broken}.Columns[{column}]"
            _add(listed, "outputColumn", refId=own, lineageId=own, name=column, **data_type(kind))
        _error_columns(listed, broken)
        _add(error, "externalMetadataColumns")
        return main

    def file(self, name: str, connection: str, columns: Mapping[str, str]) -> tuple[Stream, Stream]:
        """The lines of a flat file, and beside them the ones that do not fit the types."""
        component, reference = self._component(name, "Microsoft.FlatFileSource", "Flat File Source", 1, localeId="1058")
        _properties(component, ("RetainNulls", "System.Boolean", "true"), ("FileNameColumnName", "System.String", ""))
        _connection(component, reference, "FlatFileConnection", connection)
        outputs = _add(component, "outputs")
        main = _source_output(outputs, f"{reference}.Outputs[Flat File Source Output]", columns, "RedirectRow")
        for column in outputs.iter("outputColumn"):
            _properties(
                column, ("FastParse", "System.Boolean", "false"), ("UseBinaryFormat", "System.Boolean", "false")
            )
        broken = f"{reference}.Outputs[Flat File Source Error Output]"
        error = _add(outputs, "output", refId=broken, isErrorOut="true", name="Flat File Source Error Output")
        listed = _add(error, "outputColumns")
        line = "Flat File Source Error Output Column"
        own = f"{broken}.Columns[{line}]"
        _add(listed, "outputColumn", refId=own, lineageId=own, name=line, **data_type("text"))
        _error_columns(listed, broken)
        _add(error, "externalMetadataColumns")
        rejected = {line: Column("text", own)}
        rejected |= {name: Column("int", f"{broken}.Columns[{name}]") for name in ("ErrorCode", "ErrorColumn")}
        return main, Stream(broken, rejected)

    def derive(self, name: str, rows: Stream, new: Mapping[str, tuple[str, str]]) -> Stream:
        """Adds columns. new: name to type and expression, in which [name] is another column."""
        component, reference = self._component(name, "Microsoft.DerivedColumn", "Derived Column", 0)
        entry, exit_ = f"{reference}.Inputs[Derived Column Input]", f"{reference}.Outputs[Derived Column Output]"
        used = [column for column in rows.columns if any(f"[{column}]" in text for _, text in new.values())]
        self._input(component, entry, "Derived Column Input", rows, used)
        outputs = _add(component, "outputs")
        main = _add(
            outputs, "output", refId=exit_, name="Derived Column Output", exclusionGroup="1", synchronousInputId=entry
        )
        listed = _add(main, "outputColumns")
        added = {}
        for column, (kind, expression) in new.items():
            own = f"{exit_}.Columns[{column}]"
            item = _add(
                listed, "outputColumn", refId=own, lineageId=own, name=column, errorOrTruncationOperation="Computation",
                errorRowDisposition="FailComponent", truncationRowDisposition="FailComponent", **data_type(kind),
            )  # fmt: skip
            _expression(item, rows, expression)
            added[column] = Column(kind, own)
        _add(main, "externalMetadataColumns")
        _error_output(outputs, reference, "Derived Column Error Output", entry)
        return Stream(exit_, {**rows.columns, **added})

    def count(self, name: str, rows: Stream, variable: str) -> Stream:
        """Counts what passes. The variable has the number when the data flow has ended."""
        component, reference = self._component(name, "Microsoft.RowCount", "Row Count", 0, dispositions=False)
        entry, exit_ = f"{reference}.Inputs[Row Count Input 1]", f"{reference}.Outputs[Row Count Output 1]"
        _properties(component, ("VariableName", "System.String", f"User::{variable}"))
        inputs = _add(component, "inputs")
        _add(
            _add(inputs, "input", refId=entry, hasSideEffects="true", name="Row Count Input 1"),
            "externalMetadataColumns",
        )
        outputs = _add(component, "outputs")
        _add(
            _add(outputs, "output", refId=exit_, name="Row Count Output 1", synchronousInputId=entry),
            "externalMetadataColumns",
        )
        self._path(rows, entry, name)
        return Stream(exit_, rows.columns)

    def write(self, name: str, rows: Stream, connection: str, table: str, columns: Mapping[str, str]) -> None:
        """Bulk loads the rows. columns: the table's column to the one in the stream."""
        component, reference = self._component(name, "Microsoft.OLEDBDestination", "OLE DB Destination", 4)
        entry = f"{reference}.Inputs[OLE DB Destination Input]"
        _properties(
            component,
            ("CommandTimeout", "System.Int32", "0"),
            ("OpenRowset", "System.String", table),
            ("OpenRowsetVariable", "System.String", ""),
            ("SqlCommand", "System.String", ""),
            ("DefaultCodePage", "System.Int32", CODE_PAGE),
            ("AlwaysUseDefaultCodePage", "System.Boolean", "false"),
            ("AccessMode", "System.Int32", "3"),
            ("FastLoadKeepIdentity", "System.Boolean", "false"),
            ("FastLoadKeepNulls", "System.Boolean", "true"),
            ("FastLoadOptions", "System.String", "TABLOCK,CHECK_CONSTRAINTS"),
            ("FastLoadMaxInsertCommitSize", "System.Int32", "2147483647"),
        )
        _connection(component, reference, "OleDbConnection", connection)
        target = _add(
            _add(component, "inputs"), "input", refId=entry, name="OLE DB Destination Input",
            hasSideEffects="true", errorOrTruncationOperation="Insert", errorRowDisposition="FailComponent",
        )  # fmt: skip
        listed = _add(target, "inputColumns")
        outside = _add(target, "externalMetadataColumns", isUsed="True")
        for column, source in columns.items():
            known = rows.columns[source]
            _add(
                listed, "inputColumn", refId=f"{entry}.Columns[{source}]", cachedName=source, lineageId=known.lineage,
                externalMetadataColumnId=f"{entry}.ExternalColumns[{column}]", **_cached(known.type),
            )  # fmt: skip
            _add(
                outside,
                "externalMetadataColumn",
                refId=f"{entry}.ExternalColumns[{column}]",
                name=column,
                **data_type(known.type),
            )
        _error_output(_add(component, "outputs"), reference, "OLE DB Destination Error Output", entry)
        self._path(rows, entry, name)

    def _component(
        self, name: str, kind: str, label: str, version: int, *, dispositions: bool = True, **extra: str
    ) -> tuple[ET.Element, str]:
        reference = f"{self._reference}\\{name}"
        attributes = {
            "refId": reference,
            "componentClassID": kind,
            "contactInfo": CONTACT.format(label, version),
            "description": label,
            "name": name,
            **extra,
        }
        if dispositions:
            attributes["usesDispositions"] = "true"
        if version:
            attributes["version"] = str(version)
        return ET.SubElement(self._components, "component", attributes), reference

    def _input(self, component: ET.Element, entry: str, name: str, rows: Stream, used: Sequence[str]) -> None:
        target = _add(_add(component, "inputs"), "input", refId=entry, name=name)
        listed = _add(target, "inputColumns")
        for column in used:
            known = rows.columns[column]
            _add(
                listed, "inputColumn", refId=f"{entry}.Columns[{column}]", cachedName=column, lineageId=known.lineage,
                **_cached(known.type),
            )  # fmt: skip
        _add(target, "externalMetadataColumns")
        self._path(rows, entry, name)

    def _path(self, rows: Stream, entry: str, name: str) -> None:
        label = f"{len(self._paths) + 1} to {name}"
        _add(
            self._paths, "path", refId=f"{self._reference}.Paths[{label}]", name=label, startId=rows.output, endId=entry
        )


def _properties(parent: ET.Element, *properties: tuple[str, str, str], **extra: str) -> None:
    listed = _add(parent, "properties")
    for name, kind, value in properties:
        _add(listed, "property", dataType=kind, name=name, **extra).text = value


def _expression(parent: ET.Element, rows: Stream, text: str) -> None:
    """An expression is kept twice: with the internal ids of its columns, and the way a person wrote it."""
    internal = text
    for name, column in rows.columns.items():
        internal = internal.replace(f"[{name}]", f"#{{{column.lineage}}}")
    _properties(
        parent,
        ("Expression", "System.String", internal),
        ("FriendlyExpression", "System.String", text),
        containsID="true",
    )


def _connection(component: ET.Element, reference: str, name: str, manager: str) -> None:
    own = f"Package.ConnectionManagers[{manager}]"
    _add(
        _add(component, "connections"), "connection", refId=f"{reference}.Connections[{name}]", name=name,
        connectionManagerID=own, connectionManagerRefId=own,
    )  # fmt: skip


def _source_output(outputs: ET.Element, reference: str, columns: Mapping[str, str], if_broken: str) -> Stream:
    main = _add(outputs, "output", refId=reference, name=reference.rpartition("[")[2].rstrip("]"))
    listed = _add(main, "outputColumns")
    outside = _add(main, "externalMetadataColumns", isUsed="True")
    known = {}
    for column, kind in columns.items():
        own, external = f"{reference}.Columns[{column}]", f"{reference}.ExternalColumns[{column}]"
        _add(
            listed, "outputColumn", refId=own, lineageId=own, name=column, externalMetadataColumnId=external,
            errorOrTruncationOperation="Conversion", errorRowDisposition=if_broken, truncationRowDisposition=if_broken,
            **data_type(kind),
        )  # fmt: skip
        _add(outside, "externalMetadataColumn", refId=external, name=column, **data_type(kind))
        known[column] = Column(kind, own)
    return Stream(reference, known)


def _error_columns(listed: ET.Element, reference: str) -> None:
    for flag, name in enumerate(("ErrorCode", "ErrorColumn"), 1):
        own = f"{reference}.Columns[{name}]"
        _add(listed, "outputColumn", refId=own, lineageId=own, name=name, dataType="i4", specialFlags=str(flag))


def _error_output(outputs: ET.Element, reference: str, name: str, entry: str) -> None:
    own = f"{reference}.Outputs[{name}]"
    output = _add(
        outputs, "output", refId=own, name=name, isErrorOut="true", exclusionGroup="1", synchronousInputId=entry
    )
    _error_columns(_add(output, "outputColumns"), own)
    _add(output, "externalMetadataColumns")
