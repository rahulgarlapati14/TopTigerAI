"""Create invitation codes and manage a giveaway from the app host."""
import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

from app.db import connection
from app.giveaways import create_campaign


def timestamp(value):
    try:
        date = datetime.fromisoformat(value)
        if date.utcoffset() is not None:
            return int(date.timestamp())
    except ValueError:
        pass
    raise argparse.ArgumentTypeError('Use an ISO timestamp with a time zone offset.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create')
    create.add_argument('id')
    create.add_argument('--title', required=True)
    create.add_argument('--prize', required=True)
    create.add_argument('--rules-file', type=Path, required=True)
    create.add_argument('--opens', type=timestamp, required=True)
    create.add_argument('--closes', type=timestamp, required=True)
    create.add_argument('--codes-file', type=Path, required=True)
    for name in ('close', 'entries'):
        commands.add_parser(name).add_argument('id')
    args = parser.parse_args()

    with connection() as con:
        if args.command == 'create':
            rules = args.rules_file.read_text(encoding='utf-8').strip()
            if not rules or args.opens >= args.closes or not args.title.strip() or not args.prize.strip():
                parser.error('Provide a title, prize, rules, and an opening time before the closing time.')
            codes = create_campaign(con, args.id, args.title, args.prize, rules, args.opens, args.closes, 50)
            with args.codes_file.open('x', newline='', encoding='utf-8') as file:
                writer = csv.writer(file)
                writer.writerow(['code'])
                writer.writerows((code,) for code in codes)
        elif args.command == 'close':
            updated = con.execute('UPDATE giveaway_campaigns SET closed_at=? WHERE id=? AND closed_at IS NULL',
                                  (int(time.time()), args.id))
            if not updated.rowcount:
                parser.error('Campaign was not found or already closed.')
        else:
            writer = csv.writer(sys.stdout)
            writer.writerow(['first_name', 'last_name', 'email', 'entered_at_utc'])
            rows = con.execute('''SELECT first_name,last_name,email,redeemed_at FROM giveaway_codes
                JOIN members ON members.id=member_id WHERE campaign_id=? ORDER BY redeemed_at''', (args.id,)).fetchall()
            for row in rows:
                writer.writerow([row['first_name'], row['last_name'], row['email'],
                                 datetime.fromtimestamp(row['redeemed_at'], tz=timezone.utc).isoformat()])


if __name__ == '__main__':
    main()
