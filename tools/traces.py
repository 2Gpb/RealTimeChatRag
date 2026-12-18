import argparse
import json
from statistics import median
from uuid import UUID

from src.core.database import connect_agent


def summary(rows):
    result = {
        "requests": len(rows),
        "error_rate": sum(r["status"] != "completed" for r in rows) / len(rows)
        if rows
        else None,
    }
    for key in ("ttft_ms", "duration_ms"):
        values = [r["trace"][key] for r in rows if r["trace"].get(key) is not None]
        result["median_" + key] = median(values) if values else None
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="*", type=UUID)
    args = parser.parse_args()
    with connect_agent() as db:
        if args.ids:
            rows = db.execute(
                "SELECT status,trace FROM agent_requests WHERE request_id=ANY(%s) ORDER BY created_at",
                (args.ids,),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT status,trace FROM agent_requests WHERE trace ? 'duration_ms' ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
    result = summary(rows)
    if args.ids:
        result["requests_detail"] = rows
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
