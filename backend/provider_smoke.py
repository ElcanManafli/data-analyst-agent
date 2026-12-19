"""Explicit single synthetic test. Gemini and enterprise modes may incur provider costs."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv
from backend.plans import execute, provider_request, translate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["local", "gemini", "enterprise"])
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "synthetic.csv"
        path.write_text("example_id,example_amount\nsynthetic_a,5\nsynthetic_b,7\n", encoding="utf8")
        try:
            body, frame = provider_request("Count all rows. Return one group_aggregate step with agg count, no column and no grouping columns.", path, args.provider)
            plan = translate(body, args.provider)
            print("Provider response validated", flush=True)
            result, _ = execute(frame, plan)
            if result.shape != (1, 1) or result.iloc[0, 0] != 2:
                raise ValueError("Unexpected result")
            print("PASS: local result is two.")
        except Exception as exc:
            message = str(exc)
            print("FAILED:", type(exc).__name__, message if message.startswith(
                ("Provider ", "Invalid or unsupported plan.", "Configure ", "AI is disabled")) else "Check provider settings or result.")
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
