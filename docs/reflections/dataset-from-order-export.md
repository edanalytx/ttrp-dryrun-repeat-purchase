# Dataset from the order export

**What I built.** A reader for the order-event export and a script that turns it into `orders.parquet` and `customer_month.parquet`, with a validation report. Tests cover AC1 to AC5 with small hand-made exports.

**How I decided an order's final status.** I drop repeated `event_id`s first, then sort each order's events by `ts` and keep the last status. So an order that is fulfilled and later returned ends as RETURNED and does not count.

**Where the future could leak, and how I stopped it.** `days_since_last_order` could use an order from inside month t if I took the customer's last order over all data. I filter orders to dates before the first day of t before any feature is computed, and a test (AC3) adds orders inside t and checks that every feature stays the same.
