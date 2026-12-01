# Store data

The Docker database holds shared company data. Every user of your API can query it. It does not belong to any single user.

The six files in `documents/` are shared company policies, and they are the starting corpus you index. Files a user uploads through your API belong to that user only.

## Tables

| Table | Rows (about) | Meaning |
| --- | --- | --- |
| `customers` | 2,000 | Store customers. `city` is the customer’s city. |
| `products` | 40 | Catalog. `price_inr` is the current list price. `warranty_tier` is `premium`, `standard`, or `none`. |
| `orders` | 20,000 | One row per order. `status` is `pending`, `shipped`, `delivered`, or `cancelled`. |
| `order_items` | 40,000 | Lines on an order. `unit_price_inr` is what was charged, which can differ from the list price. |

Known people, so you can test by name:

| id | full_name | city | email |
| --- | --- | --- | --- |
| 1 | Rahul Sharma | Hyderabad | rahul.sharma@example.com |
| 2 | Priya Nair | Bangalore | priya.nair@example.com |
| 3 | Amit Shah | Mumbai | amit.shah@example.com |

Foreign-key indexes are already on this seed so joins stay fast. Indexes for tables you add (documents, chunks, jobs, query history) are part of your design.

## Revenue

Revenue is not a column.

- Line amount = `quantity * unit_price_inr`.
- Order revenue = sum of its line amounts.
- Company, city, customer, or product revenue **excludes** orders whose status is `cancelled`.
- `pending`, `shipped`, and `delivered` all count.
- Do not sum `products.price_inr` and call it revenue. That is the shelf price, not what customers paid.

## What the documents own

Refund windows, shipping fees, dispatch times, warranty length, support escalation, and employee leave are defined only in `documents/`. Do not hard-code those rules from this file. This file does not state them on purpose.

`warranty_tier` on `products` is the field the warranty policy refers to. Read that policy before you map a phrase such as “premium warranty” onto SQL.
