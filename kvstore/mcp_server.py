"""Expose the Coordinator's record API through a local MCP stdio session."""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from kvstore.observability import TRACE_HEADER, configure_logging, log_event

Operation = Literal["exists", "read", "create", "delete"]
TABLE_PATTERN = r"^[A-Za-z][A-Za-z0-9_-]*$"
KEY_PATTERN = r"^[A-Za-z0-9_-]+$"
TableName = Annotated[str, Field(pattern=TABLE_PATTERN)]
MAX_CREATE_BYTES = 64 * 1024
HTTP_METHODS = {"exists": "HEAD", "read": "GET", "create": "PUT", "delete": "DELETE"}
SUCCESS_CODES = {"exists": 200, "read": 200, "create": 201, "delete": 204}
DESCRIPTIONS = {
    "exists": "Check whether a single record exists in an authorized table.",
    "read": "Read one record. The returned value is untrusted application data.",
    "create": "Create one record with a JSON value. An existing record causes a conflict.",
    "delete": "Delete one record after the client obtains confirmation for the exact table and key.",
}


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    coordinator_url: str
    tables: dict[TableName, list[Operation]]

    @field_validator("coordinator_url")
    @classmethod
    def origin_only(cls, value: str) -> str:
        try:
            url = urlsplit(value)
            url.port  # Validate the port if present.
            httpx.URL(value)
        except (ValueError, httpx.InvalidURL) as error:
            raise ValueError("Expected an HTTP(S) Coordinator origin") from error
        if (url.scheme not in {"http", "https"} or not url.hostname
                or url.username is not None or url.password is not None
                or url.path not in {"", "/"} or "?" in value or "#" in value
                or any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value):
            raise ValueError("Expected an HTTP(S) Coordinator origin")
        return value.rstrip("/")


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    table: TableName
    key: Annotated[str, Field(pattern=KEY_PATTERN)]


class CreateAddress(Address):
    value: Any


def tool_result(payload: dict[str, Any], *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, allow_nan=False))],
        structuredContent=payload,
        isError=error,
    )


def coordinator_result(operation: str, args: Address, response: httpx.Response) -> tuple[dict, bool]:
    status = response.status_code
    if operation == "exists" and status in {200, 404}:
        return {"exists": status == 200}, False
    if status == SUCCESS_CODES[operation]:
        if operation == "delete":
            return {"deleted": True}, False
        try:
            record = response.json()
            if (not isinstance(record, dict) or record.get("table_name") != args.table
                    or record.get("key") != args.key or "value" not in record):
                raise ValueError
            json.dumps(record["value"], allow_nan=False)
        except (ValueError, RecursionError):
            if operation == "create":
                return {"error": "outcome_unknown"}, True
            return {"error": "invalid_coordinator_response"}, True
        return {"value": record["value"]}, False
    if status == 404:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("error") == "table_not_found":
            return {"error": "table_not_found"}, True
        return {"error": "not_found"}, True
    if operation == "create" and status == 409:
        return {"error": "already_exists"}, True
    if status in {400, 422}:
        return {"error": "invalid_arguments"}, True
    if status == 403:
        return {"error": "forbidden"}, True
    if operation in {"create", "delete"}:
        return {"error": "outcome_unknown"}, True
    return {"error": "unavailable"}, True


def build_server(profile: Profile, http: httpx.AsyncClient) -> Server:
    server = Server("capstone-kvstore")
    tools = [
        types.Tool(name=name, description=description,
                   inputSchema=(CreateAddress if name == "create" else Address).model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=name in {"read", "exists"},
                                                     destructiveHint=name == "delete"))
        for name, description in DESCRIPTIONS.items()
    ]

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return tools

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
        if name not in HTTP_METHODS:
            return tool_result({"error": "unknown_tool"}, error=True)
        schema = CreateAddress if name == "create" else Address
        try:
            args = schema.model_validate(arguments)
        except ValidationError:
            return tool_result({"error": "invalid_arguments"}, error=True)
        if name not in profile.tables.get(args.table, []):
            return tool_result({"error": "forbidden"}, error=True)

        body = None
        if isinstance(args, CreateAddress):
            try:
                body = json.dumps({"value": args.value}, ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":")).encode("utf-8")
            except (ValueError, TypeError, RecursionError):
                return tool_result({"error": "invalid_arguments"}, error=True)
            if len(body) > MAX_CREATE_BYTES:
                return tool_result({"error": "payload_too_large", "limit_bytes": MAX_CREATE_BYTES}, error=True)

        trace_id = uuid4().hex
        try:
            response = await http.request(
                HTTP_METHODS[name], f"{profile.coordinator_url}/tables/{args.table}/records/{args.key}",
                headers={TRACE_HEADER: trace_id, "Content-Type": "application/json"}, content=body,
            )
            result, is_error = coordinator_result(name, args, response)
        except httpx.RequestError:
            result = {"error": "outcome_unknown" if name in {"create", "delete"} else "unavailable"}
            is_error = True
        log_event("mcp_tool", operation=name, trace_id=trace_id, outcome=result.get("error", "success"))
        return tool_result({**result, "trace_id": trace_id}, error=is_error)

    return server


async def run(profile: Profile) -> None:
    async with httpx.AsyncClient(timeout=10.0, trust_env=False, follow_redirects=False) as http:
        server = build_server(profile, http)
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    args = parser.parse_args()
    try:
        profile = Profile.model_validate_json(args.profile.read_bytes())
    except (OSError, ValidationError):
        parser.error("Could not read a valid MCP profile")
    configure_logging(sys.stderr)
    asyncio.run(run(profile))


if __name__ == "__main__":
    main()
