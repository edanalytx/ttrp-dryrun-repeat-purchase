"""Read the order-event export (data/raw/export/order_events.jsonl) and turn it into one row per order.

Rules:
- A line that is not valid JSON, an unknown status, or a qty of 0 or less stops the script and names the line number.
- A repeated event (same event_id) is skipped and counted.
- An order's final status is the status of its latest event (by ts).
- An order's date is the date of its PLACED event in Indian time (UTC + 5:30).
The export file is only read, never changed.
"""
import json
from pathlib import Path

import pandas as pd

EXPORT = Path('data/raw/export/order_events.jsonl')
STATUSES = {'PLACED', 'FULFILLED', 'CANCELLED', 'RETURNED'}
IST = 'Asia/Kolkata'


class BadInput(Exception):
    """An input line breaks a rule. The message names the file and the line number."""


def read_events(path=EXPORT):
    """Return (events, skipped): unique events as a list of dicts, and how many repeated lines were skipped."""
    path = Path(path)
    seen, events, skipped = set(), [], 0
    with path.open(encoding='utf-8') as f:
        for no, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                raise BadInput(f'{path.name} line {no}: not valid JSON') from None
            if e.get('status') not in STATUSES:
                raise BadInput(f'{path.name} line {no}: unknown status {e.get("status")!r}')
            for item in e.get('lines') or []:
                if not isinstance(item.get('qty'), (int, float)) or item['qty'] <= 0:
                    raise BadInput(f'{path.name} line {no}: qty must be more than 0')
            if e['event_id'] in seen:
                skipped += 1
                continue
            seen.add(e['event_id'])
            e['_line'] = no
            events.append(e)
    return events, skipped


def orders_from_events(events):
    """One row per order: Order_ID, Customer_ID, order_date (Indian time), status (latest), units, value."""
    rows = {}
    for e in sorted(events, key=lambda e: (e['ts'], e['_line'])):
        o = rows.setdefault(e['order_id'], {'Order_ID': e['order_id'], 'Customer_ID': e['customer_id'],
                                            'placed_ts': None, 'status': None, 'units': 0, 'value': 0.0})
        o['status'] = e['status']
        if e['status'] == 'PLACED':
            o['placed_ts'] = e['ts']
            o['units'] = sum(i['qty'] for i in e['lines'])
            o['value'] = float(sum(i['qty'] * i['unit_price_inr'] for i in e['lines']))
            o['products'] = sorted({i['product_id'] for i in e['lines']})
    df = pd.DataFrame(list(rows.values()))
    if df.empty:
        return pd.DataFrame(columns=['Order_ID', 'Customer_ID', 'order_date', 'status', 'units', 'value', 'products'])
    if df['placed_ts'].isna().any():
        missing = df.loc[df['placed_ts'].isna(), 'Order_ID'].iloc[0]
        raise BadInput(f'order {missing} has no PLACED event')
    df['order_date'] = pd.to_datetime(df['placed_ts'], utc=True).dt.tz_convert(IST).dt.tz_localize(None).dt.normalize()
    df = df.drop(columns=['placed_ts']).sort_values('Order_ID').reset_index(drop=True)
    return df[['Order_ID', 'Customer_ID', 'order_date', 'status', 'units', 'value', 'products']]
