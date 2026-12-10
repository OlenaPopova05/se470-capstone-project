"""Trusted interactive CLI for the capstone's stdio MCP server."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from kvstore.mcp_server import Address, DESCRIPTIONS


def confirm_delete(table: str, key: str) -> bool:
    if not sys.stdin.isatty():
        return False
    challenge = f"delete {table} {key}"
    print(f"Delete table {table}, key {key}? Type {challenge!r} to confirm.", file=sys.stderr)
    try:
        return input() == challenge
    except (EOFError, KeyboardInterrupt):
        return False


async def invoke(profile: Path, operation: str, arguments: dict) -> int:
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "kvstore.mcp_server", "--profile", str(profile.resolve())],
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            if operation == "tools":
                tools = await session.list_tools()
                result = [tool.model_dump(exclude_none=True) for tool in tools.tools]
                print(json.dumps(result, indent=2))
                return 0
            if operation == "delete" and not confirm_delete(arguments["table"], arguments["key"]):
                print(json.dumps({"error": "delete_cancelled"}))
                return 1
            result = await session.call_tool(operation, arguments)
            print(json.dumps(result.structuredContent, indent=2))
            return int(result.isError)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    operations = parser.add_subparsers(dest="operation", required=True)
    operations.add_parser("tools")
    for name in DESCRIPTIONS:
        tool = operations.add_parser(name)
        tool.add_argument("table")
        tool.add_argument("key")
        if name == "create":
            tool.add_argument("value_json", help="JSON value, including null")
    args = parser.parse_args()
    arguments = {}
    if args.operation != "tools":
        try:
            arguments = Address(table=args.table, key=args.key).model_dump()
            if args.operation == "create":
                arguments["value"] = json.loads(args.value_json)
        except (ValidationError, ValueError):
            parser.error("Invalid table, key, or JSON value")
    raise SystemExit(asyncio.run(invoke(args.profile, args.operation, arguments)))


if __name__ == "__main__":
    main()
