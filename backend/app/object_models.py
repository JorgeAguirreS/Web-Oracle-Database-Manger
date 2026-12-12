"""Validated visual definitions; identifiers are deliberately simple and normalized."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import AppError
from .sql import MAX_SQL_LENGTH, split_script
from .tables import quote_identifier


def new_identifier(value):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_$#]{0,127}", value):
        raise AppError(
            422,
            "invalid_identifier",
            "Names must start with a letter and contain only letters, digits, _, $, or # "
            "(up to 128 characters).",
        )
    if value.upper() == "ROWID":
        raise AppError(422, "invalid_identifier", "ROWID is reserved by Oracle.")
    return value.upper()


class ColumnDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    data_type: Literal[
        "VARCHAR2",
        "NVARCHAR2",
        "CHAR",
        "NCHAR",
        "NUMBER",
        "DATE",
        "TIMESTAMP",
        "TIMESTAMP WITH TIME ZONE",
        "RAW",
        "CLOB",
        "NCLOB",
        "BLOB",
        "BINARY_FLOAT",
        "BINARY_DOUBLE",
    ] = "VARCHAR2"
    size: int | None = Field(default=None, ge=1, le=4000)
    precision: int | None = Field(default=None, ge=1, le=38)
    scale: int | None = Field(default=None, ge=-84, le=127)
    fractional_seconds: int = Field(default=6, ge=0, le=9)
    nullable: bool = True
    primary_key: bool = False

    _name = field_validator("name")(new_identifier)

    @model_validator(mode="after")
    def valid_type(self):
        limits = {"VARCHAR2": 4000, "NVARCHAR2": 1000, "CHAR": 2000, "NCHAR": 1000, "RAW": 2000}
        if self.data_type in limits and (self.size is None or self.size > limits[self.data_type]):
            raise AppError(
                422,
                "invalid_size",
                f"{self.data_type} requires a size from 1 to {limits[self.data_type]}.",
            )
        if self.data_type == "NUMBER" and self.scale is not None and self.precision is None:
            raise AppError(422, "invalid_precision", "Specify NUMBER precision when using a scale.")
        if self.primary_key and self.data_type in {"CLOB", "NCLOB", "BLOB"}:
            raise AppError(422, "invalid_primary_key", "LOB columns cannot be primary keys.")
        return self

    def type_sql(self):
        if self.data_type in {"VARCHAR2", "CHAR"}:
            return f"{self.data_type}({self.size} BYTE)"
        if self.data_type in {"NVARCHAR2", "NCHAR", "RAW"}:
            return f"{self.data_type}({self.size})"
        if self.data_type == "NUMBER" and self.precision is not None:
            scale = f",{self.scale}" if self.scale is not None else ""
            return f"NUMBER({self.precision}{scale})"
        if self.data_type.startswith("TIMESTAMP"):
            suffix = " WITH TIME ZONE" if "WITH" in self.data_type else ""
            return f"TIMESTAMP({self.fractional_seconds}){suffix}"
        return self.data_type


class TableDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["table"]
    name: str
    columns: list[ColumnDefinition] = Field(min_length=1, max_length=64)
    confirmed: bool = False

    _name = field_validator("name")(new_identifier)

    @model_validator(mode="after")
    def unique_columns(self):
        if len({column.name for column in self.columns}) != len(self.columns):
            raise AppError(422, "duplicate_column", "Column names must be unique.")
        if sum(column.primary_key for column in self.columns) > 32:
            raise AppError(422, "invalid_primary_key", "A primary key supports at most 32 columns.")
        return self

    def sql(self):
        fields = [
            f"  {quote_identifier(c.name)} {c.type_sql()}"
            + (" NOT NULL" if not c.nullable or c.primary_key else "")
            for c in self.columns
        ]
        keys = [quote_identifier(c.name) for c in self.columns if c.primary_key]
        if keys:
            fields.append("  PRIMARY KEY (" + ", ".join(keys) + ")")
        return f"CREATE TABLE {quote_identifier(self.name)} (\n" + ",\n".join(fields) + "\n)"


class ViewDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["view"]
    name: str
    select_sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH - 256)
    confirmed: bool = False

    _name = field_validator("name")(new_identifier)

    def sql(self):
        parts = split_script(self.select_sql)
        if len(parts) != 1 or parts[0]["kind"] != "query":
            raise AppError(422, "invalid_view", "A view requires exactly one SELECT definition.")
        return f"CREATE VIEW {quote_identifier(self.name)} AS\n{parts[0]['sql']}\n"


ObjectDefinition = Annotated[TableDefinition | ViewDefinition, Field(discriminator="kind")]
