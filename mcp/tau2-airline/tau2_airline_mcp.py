#!/usr/bin/env python3
"""
MCP stdio server exposing all 14 official sierra-research/tau2-bench Airline tools
for Claude Code evaluation.

Environment variables:
  TAU2_DB_PATH     : Path to initial db.json (defaults to official db.json)
  TAU2_STATE_OUT   : Path where current DB JSON is saved after every write tool call
  TAU2_TRACE_OUT   : Path to JSONL log recording every tool call and result
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from tau2_airline_core import AirlineTools, FlightDB, OFFICIAL_DB_PATH, serialize_result

TOOL_SCHEMAS = [
    {
        "name": "book_reservation",
        "description": "Book a flight reservation. Validates flight availability, seats, total price (flights + $30/passenger insurance + $50/nonfree_baggage), and payment balances.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "user_id": {"type": "string", "description": "User ID, e.g. 'sara_doe_496'."},
                "origin": {"type": "string", "description": "Origin IATA code, e.g. 'SFO'."},
                "destination": {"type": "string", "description": "Destination IATA code, e.g. 'JFK'."},
                "flight_type": {"type": "string", "enum": ["one_way", "round_trip"]},
                "cabin": {"type": "string", "enum": ["basic_economy", "economy", "business"]},
                "flights": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "flight_number": {"type": "string"},
                            "date": {"type": "string", "description": "YYYY-MM-DD"},
                        },
                        "required": ["flight_number", "date"],
                    },
                },
                "passengers": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "first_name": {"type": "string"},
                            "last_name": {"type": "string"},
                            "dob": {"type": "string", "description": "YYYY-MM-DD"},
                        },
                        "required": ["first_name", "last_name", "dob"],
                    },
                },
                "payment_methods": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "payment_id": {"type": "string"},
                            "amount": {"type": "integer"},
                        },
                        "required": ["payment_id", "amount"],
                    },
                },
                "total_baggages": {"type": "integer"},
                "nonfree_baggages": {"type": "integer"},
                "insurance": {"type": "string", "enum": ["yes", "no"]},
            },
            "required": [
                "user_id", "origin", "destination", "flight_type", "cabin",
                "flights", "passengers", "payment_methods",
                "total_baggages", "nonfree_baggages", "insurance",
            ],
        },
    },
    {
        "name": "calculate",
        "description": "Calculate the result of a mathematical expression containing numbers, +, -, *, /, parentheses, and spaces.",
        "inputSchema": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "name": "cancel_reservation",
        "description": "Cancel an entire reservation and issue refunds to original payment methods. Note: API does NOT check policy eligibility; you must check policy first.",
        "inputSchema": {
            "type": "object",
            "properties": {"reservation_id": {"type": "string", "description": "Reservation ID, e.g. 'ZFA04Y'."}},
            "required": ["reservation_id"],
        },
    },
    {
        "name": "get_reservation_details",
        "description": "Get the full details of a reservation.",
        "inputSchema": {
            "type": "object",
            "properties": {"reservation_id": {"type": "string"}},
            "required": ["reservation_id"],
        },
    },
    {
        "name": "get_user_details",
        "description": "Get details of a user, including membership, payment methods, saved passengers, and reservation IDs.",
        "inputSchema": {
            "type": "object",
            "properties": {"user_id": {"type": "string"}},
            "required": ["user_id"],
        },
    },
    {
        "name": "list_all_airports",
        "description": "Return the list of all 20 available airports with IATA codes and city names.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_direct_flight",
        "description": "Search for available direct flights between origin and destination IATA codes on date (YYYY-MM-DD).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "origin": {"type": "string"},
                "destination": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["origin", "destination", "date"],
        },
    },
    {
        "name": "search_onestop_flight",
        "description": "Search for available one-stop connecting flights between origin and destination IATA codes on date (YYYY-MM-DD).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "origin": {"type": "string"},
                "destination": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["origin", "destination", "date"],
        },
    },
    {
        "name": "send_certificate",
        "description": "Send a travel certificate of the specified dollar amount to a user. Be careful and check compensation policy first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "user_id": {"type": "string"},
                "amount": {"type": "integer"},
            },
            "required": ["user_id", "amount"],
        },
    },
    {
        "name": "transfer_to_human_agents",
        "description": "Transfer the user to a human agent with a summary of the issue. Only transfer if user explicitly asks or the request cannot be handled within policy/tools.",
        "inputSchema": {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
        },
    },
    {
        "name": "update_reservation_baggages",
        "description": "Update baggage counts on a reservation (charges $50 per added non-free baggage).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reservation_id": {"type": "string"},
                "total_baggages": {"type": "integer"},
                "nonfree_baggages": {"type": "integer"},
                "payment_id": {"type": "string"},
            },
            "required": ["reservation_id", "total_baggages", "nonfree_baggages", "payment_id"],
        },
    },
    {
        "name": "update_reservation_flights",
        "description": "Update flights and/or cabin class on a reservation. `flights` must contain ALL flight segments in the ENTIRE new reservation (including unchanged segments).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reservation_id": {"type": "string"},
                "cabin": {"type": "string", "enum": ["basic_economy", "economy", "business"]},
                "flights": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "flight_number": {"type": "string"},
                            "date": {"type": "string", "description": "YYYY-MM-DD"},
                        },
                        "required": ["flight_number", "date"],
                    },
                },
                "payment_id": {"type": "string"},
            },
            "required": ["reservation_id", "cabin", "flights", "payment_id"],
        },
    },
    {
        "name": "update_reservation_passengers",
        "description": "Update passenger details on a reservation (number of passengers must stay the same).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reservation_id": {"type": "string"},
                "passengers": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "first_name": {"type": "string"},
                            "last_name": {"type": "string"},
                            "dob": {"type": "string", "description": "YYYY-MM-DD"},
                        },
                        "required": ["first_name", "last_name", "dob"],
                    },
                },
            },
            "required": ["reservation_id", "passengers"],
        },
    },
    {
        "name": "get_flight_status",
        "description": "Get the status of a flight on a specific date (available, delayed, on time, flying, landed, cancelled).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "flight_number": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["flight_number", "date"],
        },
    },
]

WRITE_TOOLS = {
    "book_reservation",
    "cancel_reservation",
    "send_certificate",
    "update_reservation_baggages",
    "update_reservation_flights",
    "update_reservation_passengers",
}


def send(msg: dict):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    db_path = pathlib.Path(os.environ.get("TAU2_DB_PATH", str(OFFICIAL_DB_PATH)))
    state_out = pathlib.Path(os.environ["TAU2_STATE_OUT"]) if os.environ.get("TAU2_STATE_OUT") else None
    trace_out = pathlib.Path(os.environ["TAU2_TRACE_OUT"]) if os.environ.get("TAU2_TRACE_OUT") else None

    db = FlightDB.load(db_path)
    tools = AirlineTools(db)

    # Write initial state snapshot so evaluator always has a state file even if 0 writes happen
    if state_out:
        state_out.parent.mkdir(parents=True, exist_ok=True)
        db.dump_file(state_out)

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue

        mid = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "tau2-airline", "version": "1.0.0"},
                },
            })
        elif method in ("notifications/initialized", "notifications/cancelled"):
            continue
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOL_SCHEMAS}})
        elif method == "tools/call":
            tname = params.get("name", "")
            targs = params.get("arguments") or {}
            try:
                res = tools.call(tname, targs)
                res_str = serialize_result(res)
                is_err = False
                if state_out and tname in WRITE_TOOLS:
                    db.dump_file(state_out)
            except Exception as e:
                res_str = f"Error: {e}"
                is_err = True

            if trace_out:
                trace_out.parent.mkdir(parents=True, exist_ok=True)
                with trace_out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "name": tname,
                        "arguments": targs,
                        "is_error": is_err,
                        "result_preview": res_str[:300],
                    }, ensure_ascii=False) + "\n")

            send({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "content": [{"type": "text", "text": res_str}],
                    "isError": is_err,
                },
            })
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method: {method}"}})


if __name__ == "__main__":
    main()
