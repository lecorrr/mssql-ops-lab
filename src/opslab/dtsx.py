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


def _add(parent: ET.Element, tag: str, **attributes: str) -> ET.Element:
    """For attributes with plain names. Those of a namespace come as a dictionary, straight to ET.SubElement."""
    return ET.SubElement(parent, tag, attributes)


def _dts(parent: ET.Element | None, tag: str, **attributes: str | None) -> ET.Element:
    named = {f"{{{DTS}}}{key}": value for key, value in attributes.items() if value is not None}
    if parent is None:
        return ET.Element(f"{{{DTS}}}{tag}", named)
    return ET.SubElement(parent, f"{{{DTS}}}{tag}", named)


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
