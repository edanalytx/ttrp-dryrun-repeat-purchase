"""Tests for the export reader and the customer-month dataset: one or more per point AC1 to AC5."""
import json

import pandas as pd
import pytest

from src.build_dataset import COLUMNS, build, months_from
from src.read_export import BadInput, orders_from_events, read_events


def ev(eid, oid, ts, status, cid='C1', lines=None):
    e = {'event_id': eid, 'order_id': oid, 'customer_id': cid, 'ts': ts, 'status': status}
    if status == 'PLACED':
        e['lines'] = lines or [{'product_id': 'P1', 'qty': 2, 'unit_price_inr': 100}]
    return e


def write_export(tmp_path, events, months=('2025-01', '2025-02', '2025-03', '2025-04', '2025-05', '2025-06', '2025-07')):
    ex = tmp_path / 'order_events.jsonl'
    ex.write_text(''.join(json.dumps(e) + '\n' for e in events), encoding='utf-8')
    cov = tmp_path / 'coverage.json'
    cov.write_text(json.dumps({'complete_months': list(months)}), encoding='utf-8')
    return ex, cov


# AC1: repeated events count once; a returned order does not count.
def test_ac1_repeated_event_and_returned_order(tmp_path):
    ex, cov = write_export(tmp_path, [
        ev('E1', 'O1', '2025-01-05T05:00:00Z', 'PLACED'),
        ev('E2', 'O1', '2025-01-06T05:00:00Z', 'FULFILLED'),
        ev('E2', 'O1', '2025-01-06T05:00:00Z', 'FULFILLED'),
        ev('E3', 'O2', '2025-01-07T05:00:00Z', 'PLACED'),
        ev('E4', 'O2', '2025-01-08T05:00:00Z', 'FULFILLED'),
        ev('E5', 'O2', '2025-01-20T05:00:00Z', 'RETURNED'),
    ])
    orders, data, report = build(ex, cov, tmp_path / 'out')
    assert len(orders) == 2
    assert list(orders['status']) == ['FULFILLED', 'RETURNED']
    assert report['repeated_events_skipped'] == 1
    row = data[data['forecast_month'] == '2025-07'].iloc[0]
    assert row['orders_6m'] == 1          # only O1 counts


# AC2: the month comes from Indian time.
def test_ac2_order_late_on_31_march_utc_is_april_in_india(tmp_path):
    events, _ = read_events(write_export(tmp_path, [ev('E1', 'O1', '2025-03-31T20:00:00Z', 'PLACED')])[0])
    orders = orders_from_events(events)
    assert orders.loc[0, 'order_date'] == pd.Timestamp('2025-04-01')


# AC3: changing only events inside month t changes only the target.
def test_ac3_no_feature_looks_inside_month_t(tmp_path):
    before = [ev('E1', 'O1', '2025-03-10T05:00:00Z', 'PLACED'), ev('E2', 'O1', '2025-03-11T05:00:00Z', 'FULFILLED'),
              ev('E3', 'O2', '2025-06-20T05:00:00Z', 'PLACED'), ev('E4', 'O2', '2025-06-21T05:00:00Z', 'FULFILLED')]
    inside = [ev('E5', 'O3', '2025-07-03T05:00:00Z', 'PLACED', lines=[{'product_id': 'P9', 'qty': 50, 'unit_price_inr': 999}]),
              ev('E6', 'O3', '2025-07-04T05:00:00Z', 'FULFILLED')]
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    a = build(*write_export(tmp_path / 'a', before), tmp_path / 'oa')[1]
    b = build(*write_export(tmp_path / 'b', before + inside), tmp_path / 'ob')[1]
    features = [c for c in COLUMNS if c not in ('Customer_ID', 'forecast_month', 'buys_next_month')]
    pd.testing.assert_frame_equal(a[features], b[features])
    assert list(a['buys_next_month']) == [0] and list(b['buys_next_month']) == [1]


# AC4: keys, columns, target values, months from coverage.json.
def test_ac4_shape_of_the_dataset():
    _, data, _ = build(out='data/processed')
    assert list(data.columns) == COLUMNS
    assert not data.duplicated(['Customer_ID', 'forecast_month']).any()
    assert set(data['buys_next_month']) <= {0, 1}


def test_ac4_missing_month_stops(tmp_path):
    cov = tmp_path / 'coverage.json'
    cov.write_text(json.dumps({'complete_months': ['2025-01', '2025-03']}), encoding='utf-8')
    with pytest.raises(BadInput, match='2025-02'):
        months_from(cov)


# AC5: bad lines stop the script with the line number; the export is not changed.
@pytest.mark.parametrize('line,msg', [
    ('{not json', 'line 2: not valid JSON'),
    (json.dumps(ev('E9', 'O9', '2025-01-01T00:00:00Z', 'SHIPPED')), 'line 2: unknown status'),
    (json.dumps(ev('E9', 'O9', '2025-01-01T00:00:00Z', 'PLACED', lines=[{'product_id': 'P1', 'qty': 0, 'unit_price_inr': 5}])), 'line 2: qty'),
])
def test_ac5_bad_line_names_its_number(tmp_path, line, msg):
    ex = tmp_path / 'order_events.jsonl'
    text = json.dumps(ev('E1', 'O1', '2025-01-01T00:00:00Z', 'PLACED')) + '\n' + line + '\n'
    ex.write_text(text, encoding='utf-8')
    with pytest.raises(BadInput, match=msg):
        read_events(ex)
    assert ex.read_text(encoding='utf-8') == text
