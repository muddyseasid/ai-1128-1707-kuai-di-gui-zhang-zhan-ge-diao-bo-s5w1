import argparse
import json
import os
from pathlib import Path

from .locker_scans.service import import_compartment_scans
from .parcel_handoff.export import export_spillover_sheet_csv
from .parcel_handoff.service import locker_transfer_log_history, sign_spillover_sheet
from .parcel_handoff.storage import LockerTransferLog
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import SpilloverSheetDesk


def build_parser():
    parser = argparse.ArgumentParser(prog='parcelbank', description=TITLE)
    parser.add_argument('--data', type=Path, help='带原始记录与回执的输入目录')
    parser.add_argument('--state', type=Path, default=Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    commands = parser.add_subparsers(dest='task', required=True)
    commands.add_parser('inbox', help='接收和隔离统计')
    commands.add_parser('backcheck', help='按时间窗口对比历史基线')
    commands.add_parser('history', help='查看签发历史')
    detail = commands.add_parser('ticket', help='查看单据的模型和复核证据')
    detail.add_argument('key')
    compartment_scan_intake = commands.add_parser('check-csv', help='校验外部数据并列出故障行')
    compartment_scan_intake.add_argument('file', type=Path)
    draw = commands.add_parser('plan', help='生成待签发计划')
    draw.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    draw.add_argument('--export', type=Path)
    draw.add_argument('--summary', dest='compact', action='store_true')
    issue = commands.add_parser('publish', help='用已审计划摘要和台账版本签发')
    issue.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    issue.add_argument('--expect', type=int, required=True)
    issue.add_argument('--document', required=True)
    issue.add_argument('--operator', required=True)
    return parser


def present_plan(spillover_sheet_desk, args):
    data = spillover_sheet_desk.preview_spillover_sheet(args.budget)
    if args.export:
        args.export.write_text(export_spillover_sheet_csv(data['plan']), encoding='utf-8')
    if args.compact:
        return {'document': data['document'], 'model': data['model'], 'audit': data['plan']['audit'],
                'backcheck': data['backcheck']['overall'], 'metric': data['backcheck']['metric']}
    return data


def run(args):
    if args.task == 'check-csv':
        result = import_compartment_scans(args.file.read_text(encoding='utf-8-sig'))
        return {'accepted': len(result.records), 'retries': result.compartment_scan_retries,
                'rejected': [{'line': row.line, 'key': row.key, 'reason': row.reason} for row in result.compartment_scan_rejections]}
    if args.task == 'history':
        return locker_transfer_log_history(LockerTransferLog(args.state))
    spillover_sheet_desk = SpilloverSheetDesk(args.data) if args.data else SpilloverSheetDesk()
    if args.task == 'inbox':
        return spillover_sheet_desk.survey()
    if args.task == 'backcheck':
        return spillover_sheet_desk.compartment_check_report.serialize()
    if args.task == 'ticket':
        result = spillover_sheet_desk.detail(args.key)
        if result is None:
            raise ValueError('unknown_ticket')
        return result
    if args.task == 'plan':
        return present_plan(spillover_sheet_desk, args)
    return sign_spillover_sheet(LockerTransferLog(args.state), spillover_sheet_desk.spillover_sheet(args.budget), args.document, args.expect, args.operator)


def main():
    parser = build_parser()
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()
