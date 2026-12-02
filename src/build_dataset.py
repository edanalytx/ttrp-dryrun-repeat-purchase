"""Build data/processed/customer_month.parquet from the order export (run with: make data).

For each forecast month t, the features use only fulfilled orders dated before the first day of t.
The target buys_next_month is the only column that looks inside month t.
"""
import json
import sys
from pathlib import Path

import pandas as pd

from src.read_export import EXPORT, BadInput, orders_from_events, read_events

OUT = Path('data/processed')
COVERAGE = Path('data/raw/export/coverage.json')
COLUMNS = ['Customer_ID', 'forecast_month', 'orders_1m', 'orders_3m', 'orders_6m', 'units_3m', 'value_3m',
           'avg_order_value_3m', 'active_months_6m', 'days_since_last_order', 'distinct_products_3m',
           'month_of_year', 'buys_next_month']


def months_from(coverage_path=COVERAGE):
    months = json.loads(Path(coverage_path).read_text(encoding='utf-8'))['complete_months']
    periods = pd.PeriodIndex(sorted(months), freq='M')
    full = pd.period_range(periods.min(), periods.max(), freq='M')
    gap = sorted(set(full) - set(periods))
    if gap:
        raise BadInput(f'{Path(coverage_path).name}: month {gap[0]} is missing')
    return list(periods)


def customer_month(orders, months):
    """One row per customer and forecast month t (t from the 7th complete month on, so 6 months of history exist)."""
    done = orders[orders['status'] == 'FULFILLED'].copy()
    done['month'] = done['order_date'].dt.to_period('M')
    rows = []
    for t in months[6:]:
        start = t.to_timestamp()
        past = done[done['order_date'] < start]
        last6 = past[past['month'] >= t - 6]
        last3 = past[past['month'] >= t - 3]
        last1 = past[past['month'] >= t - 1]
        inside = set(done.loc[done['month'] == t, 'Customer_ID'])
        for cid in sorted(set(last6['Customer_ID'])):
            c6, c3, c1 = (d[d['Customer_ID'] == cid] for d in (last6, last3, last1))
            value3 = float(c3['value'].sum())
            rows.append({
                'Customer_ID': cid, 'forecast_month': str(t),
                'orders_1m': len(c1), 'orders_3m': len(c3), 'orders_6m': len(c6),
                'units_3m': int(c3['units'].sum()), 'value_3m': value3,
                'avg_order_value_3m': value3 / len(c3) if len(c3) else 0.0,
                'active_months_6m': c6['month'].nunique(),
                'days_since_last_order': int((start - past.loc[past['Customer_ID'] == cid, 'order_date'].max()).days),
                'distinct_products_3m': len({p for ps in c3['products'] for p in ps}),
                'month_of_year': f'{t.month:02d}',
                'buys_next_month': int(cid in inside),
            })
    df = pd.DataFrame(rows, columns=COLUMNS)
    return df.sort_values(['Customer_ID', 'forecast_month']).reset_index(drop=True)


def build(export=EXPORT, coverage=COVERAGE, out=OUT):
    events, skipped = read_events(export)
    orders = orders_from_events(events)
    months = months_from(coverage)
    data = customer_month(orders, months)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    orders.drop(columns=['products']).to_parquet(out / 'orders.parquet', index=False)
    data.to_parquet(out / 'customer_month.parquet', index=False)
    report = {'events_read': len(events) + skipped, 'repeated_events_skipped': skipped,
              'orders_by_final_status': {k: int(v) for k, v in orders['status'].value_counts().sort_index().items()},
              'rows_written': len(data), 'months_used': [str(m) for m in months]}
    (out / 'validation_report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return orders, data, report


def main():
    try:
        _, _, report = build()
    except BadInput as e:
        print(f'Stopped: {e}', file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
