"""Explicit local budget administration. No SDK imports or network operations."""
import argparse
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys
from tempfile import gettempdir

from src.utility.llm_budget import Ledger, production_directory
from src.utility.llm_policy import UNIT, SafetyError, integer, read_config, require


def yen_amount(text):
    value = Decimal(text)
    require(value.is_finite() and 0 <= value < 10**12 and value.as_tuple().exponent >= -6)
    return integer(int(value * UNIT))


def main(argv=None):
    parser = argparse.ArgumentParser(description="GM-AI 内部予算（API提供元への入金操作はありません）")
    parser.add_argument("--sandbox", type=Path, help="実験専用。TEMP配下の専用ディレクトリ")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="残高0円で初期化")
    charge = commands.add_parser("charge")
    charge.add_argument("--id", required=True)
    group = charge.add_mutually_exclusive_group(required=True)
    group.add_argument("--yen")
    group.add_argument("--initial", action="store_true", help="設定の初回予定額を明示加算")
    commands.add_parser("status")
    commands.add_parser("pending")
    resolve = commands.add_parser("resolve")
    resolve.add_argument("request_id")
    group = resolve.add_mutually_exclusive_group(required=True)
    group.add_argument("--verified-yen", help="提供元で確認した内部換算額")
    group.add_argument("--full-reserve", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = read_config()
        if args.sandbox is None:
            directory = production_directory()
        else:
            directory = args.sandbox.resolve()
            temp = Path(gettempdir()).resolve()
            require(directory.is_relative_to(temp) and directory != temp, "invalid_sandbox")
        ledger = Ledger(directory)
        if args.command == "init":
            ledger.initialize()
        elif args.command == "charge":
            amount = config["limits_yen"]["initial_charge"] * UNIT if args.initial else yen_amount(args.yen)
            ledger.charge(args.id, amount)
        elif args.command == "resolve":
            amount = None if args.full_reserve else yen_amount(args.verified_yen)
            ledger.resolve(args.request_id, amount)
        status = ledger.status(config)
        if args.command == "pending":
            output = {key: r for key, r in status["requests"].items() if r["state"] in ("reserved", "unknown")}
        else:
            status["summary_yen"] = {k: str(Decimal(status[k]) / UNIT)
                                     for k in ("charged", "settled", "pending", "available")}
            output = status
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except FileNotFoundError:
        print("台帳未初期化または構成ファイル消失。自動生成・復旧は行いません。", file=sys.stderr)
    except SafetyError as exc:
        print(f"予算操作停止 ({exc})", file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, InvalidOperation) as exc:
        print(f"予算操作停止 ({type(exc).__name__})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
