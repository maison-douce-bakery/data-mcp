"""Run the real report SQL of dbhub.toml against small fixtures in PostgreSQL, the engine DBHub reads.

Needs TEST_DATABASE_URL, the URL of a PostgreSQL server where the tests may create and drop a schema (CI starts one).
Without it the report tests are skipped, except in CI where a missing URL is an error.
"""
import os
import re
import tomllib
import unittest
import uuid
from pathlib import Path

import psycopg

CONFIG = tomllib.loads((Path(__file__).parents[1] / "dbhub.toml").read_text())
TOOLS = {t["name"]: t for t in CONFIG["tools"]}


class ConfigTests(unittest.TestCase):
    def test_only_read_only_report_tools_are_exposed(self):
        self.assertNotIn("execute_sql", TOOLS)
        self.assertTrue(all(t["readonly"] for t in TOOLS.values()))

    def test_placeholders_match_the_parameters(self):
        for name, tool in TOOLS.items():
            used = {int(n) for n in re.findall(r"\$(\d+)", tool["statement"])}
            declared = len(tool.get("parameters", []))
            self.assertEqual(used, set(range(1, declared + 1)), name)

    def test_row_cap_is_a_literal_limit_equal_to_max_rows(self):
        for name, tool in TOOLS.items():
            limits = re.findall(r"LIMIT (\d+)\s*$", tool["statement"].strip())
            if limits:
                self.assertEqual(int(limits[-1]), tool["max_rows"], name)


class Database:
    """A connection whose schema is private to one test; a wrapper because psycopg connections have no executemany."""

    def __init__(self, url):
        self.schema = f"t_{uuid.uuid4().hex[:12]}"
        self.connection = psycopg.connect(url, autocommit=True)
        self.connection.execute(f"CREATE SCHEMA {self.schema}")
        self.connection.execute(f"SET search_path TO {self.schema}")

    def execute(self, sql, params=None):
        return self.connection.execute(sql, params)

    def executemany(self, sql, rows):
        with self.connection.cursor() as cursor:
            cursor.executemany(sql, rows)

    def close(self):
        self.connection.execute(f"DROP SCHEMA {self.schema} CASCADE")
        self.connection.close()


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = os.environ.get("TEST_DATABASE_URL")
        if not cls.url:
            if os.environ.get("CI"):
                raise RuntimeError("TEST_DATABASE_URL is not set")
            raise unittest.SkipTest("set TEST_DATABASE_URL to a PostgreSQL server to run the report tests")

    def setUp(self):
        self.db = Database(self.url)
        sales_days = [
            # business_date, branch_id, name, orders, lines, gross, discount, net, tax, revenue, refund, net_after_refund
            ("2026-10-01", 1, "Main", 1, 1, 100, 0, 100, 0, 100, 0, 100),
            ("2026-10-02", 1, "Main", 3, 3, 900, 0, 900, 0, 900, 50, 850),
            ("2026-10-02", 2, "Other", 1, 1, 500, 0, 500, 0, 500, 0, 500),
            # Outside the periods used below.
            ("2026-09-30", 1, "Main", 1, 1, 9999, 0, 9999, 0, 9999, 0, 9999),
            ("2026-10-03", 1, "Main", 1, 1, 9999, 0, 9999, 0, 9999, 0, 9999),
        ]
        self.db.execute(
            """CREATE TABLE rpt_daily_sales (business_date DATE, branch_id INT, branch_name VARCHAR,
               order_count INT, customer_order_count INT, line_count INT, gross_amount DECIMAL(18,2),
               discount_amount DECIMAL(18,2), net_amount DECIMAL(18,2), tax_amount DECIMAL(18,2),
               revenue_amount DECIMAL(18,2), refund_amount_by_sale_date DECIMAL(18,2),
               net_revenue_amount_by_sale_date DECIMAL(18,2))"""
        )
        self.db.executemany(
            "INSERT INTO rpt_daily_sales VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [(d, b, n, o, o, li, g, di, ne, t, r, rf, nr) for d, b, n, o, li, g, di, ne, t, r, rf, nr in sales_days],
        )
        # Receipts behind the days above (MAIN: 4 receipts, one anonymous, one customer twice), plus excluded ones.
        self.db.execute(
            """CREATE TABLE fct_sales (business_date DATE, branch_id INT, customer_id INT, channel VARCHAR,
               is_sold BOOLEAN, total_amount DECIMAL(18,2), refund_amount DECIMAL(18,2),
               net_after_refund_amount DECIMAL(18,2))"""
        )
        receipts = [
            ("2026-10-01", 1, 1, "IN_STORE", True, 100, 0, 100),
            ("2026-10-02", 1, 1, "IN_STORE", True, 400, 50, 350),
            ("2026-10-02", 1, None, "DELIVERY", True, 200, 0, 200),
            ("2026-10-02", 1, 2, "DELIVERY", True, 300, 0, 300),
            ("2026-10-02", 2, 3, "IN_STORE", True, 500, 0, 500),
            ("2026-10-02", 1, 9, "IN_STORE", False, 9999, 0, 9999),
            ("2026-09-30", 1, 9, "IN_STORE", True, 9999, 0, 9999),
            ("2026-10-03", 1, 9, "IN_STORE", True, 9999, 0, 9999),
        ]
        self.db.executemany("INSERT INTO fct_sales VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", receipts)

    def tearDown(self):
        self.db.close()

    def report(self, name, **kwargs):
        """Run a report the way DBHub does: the parameters travel as text and PostgreSQL infers their types."""
        tool = TOOLS[name]
        values = {f"p{i}": str(kwargs.get(p["name"], p.get("default")))
                  for i, p in enumerate(tool.get("parameters", []), 1)}
        statement = re.sub(r"\$(\d+)", lambda m: f"%(p{m.group(1)})s", tool["statement"].replace("%", "%%"))
        result = self.db.execute(statement, values)
        columns = [c.name for c in result.description]
        return [dict(zip(columns, row)) for row in result.fetchall()]

    def sales(self, name="get_sales_summary", **kwargs):
        return self.report(name, start_date="2026-10-01", end_date="2026-10-02", **kwargs)

    def test_summary_is_inclusive_weighted_and_scoped_by_branch(self):
        row = self.sales()[0]
        self.assertEqual((row["order_count"], row["receipt_revenue"], row["refund_amount"]), (5, 1500, 50))
        self.assertEqual(row["net_revenue_after_refund"], 1450)
        self.assertEqual(row["average_order_value"], 300)
        main = self.sales(branch_id=1)[0]
        self.assertEqual((main["order_count"], main["receipt_revenue"], main["average_order_value"]), (4, 1000, 250))

    def test_unknown_branch_and_empty_period_return_no_row_not_zeros(self):
        self.assertEqual(self.sales(branch_id=99), [])
        self.assertEqual(self.report("get_sales_summary", start_date="2025-01-01", end_date="2025-01-31"), [])
        with self.assertRaises(psycopg.errors.InvalidDatetimeFormat):
            self.report("get_sales_summary", start_date="invalid-date", end_date="2026-10-02")

    def test_comparison_keeps_a_missing_baseline_missing(self):
        rows = self.sales("get_sales_comparison", previous_start_date="2026-10-01", previous_end_date="2026-10-01",
                          branch_id=1)
        self.assertEqual({r["period"]: r["receipt_revenue"] for r in rows}, {"current": 1000, "previous": 100})
        rows = self.sales("get_sales_comparison", previous_start_date="2025-01-01", previous_end_date="2025-01-02")
        self.assertEqual([r["period"] for r in rows], ["current"])

    def test_trend_weights_the_order_value_by_orders(self):
        day = {str(r["business_date"]): r for r in self.sales("get_sales_trend")}["2026-10-02"]
        self.assertEqual((day["order_count"], day["receipt_revenue"], day["average_order_value"]), (4, 1400, 350))

    def test_branch_ranking_and_channel_mix_add_up_to_the_summary(self):
        summary = self.sales()[0]
        for name in ("get_branch_performance", "get_channel_performance"):
            rows = self.sales(name)
            for metric in ("order_count", "receipt_revenue", "net_revenue_after_refund"):
                self.assertEqual(sum(r[metric] for r in rows), summary[metric], (name, metric))
        self.assertEqual([r["branch_id"] for r in self.sales("get_branch_performance")], [1, 2])

    def test_unsold_receipts_never_count(self):
        channels = {r["channel"] for r in self.sales("get_channel_performance")}
        self.assertEqual(channels, {"IN_STORE", "DELIVERY"})
        self.assertEqual(sum(r["receipt_revenue"] for r in self.sales("get_channel_performance")), 1500)

    def test_segments_do_not_count_anonymous_receipts_as_people(self):
        segments = {r["segment"]: r for r in self.sales("get_customer_purchase_segments", branch_id=1)}
        self.assertEqual(segments["identified_repeat_in_period"]["identified_customer_count"], 1)
        self.assertEqual(segments["identified_repeat_in_period"]["order_count"], 2)
        self.assertEqual(segments["anonymous"]["identified_customer_count"], 0)
        self.assertEqual(segments["anonymous"]["order_count"], 1)
        self.assertEqual(segments["identified_one_order"]["identified_customer_count"], 1)

    def test_product_ranking_keeps_units_apart(self):
        self.db.execute(
            """CREATE TABLE rpt_product_sales AS
               SELECT DATE '2026-10-01' AS business_date, 1 AS branch_id, 1 AS product_id, 'P1' AS sku,
               'Product' AS product_name, 'FINISHED' AS product_type, 'Bakery' AS category_name, 'EA' AS uom_code,
               1 AS order_count, 10 AS sold_quantity, 1 AS returned_quantity, 9 AS net_quantity,
               100 AS gross_amount, 10 AS discount_amount, 10 AS refund_amount, 80 AS net_after_refund_amount
               UNION ALL SELECT DATE '2026-10-02', 1, 1, 'P1', 'Product', 'FINISHED', 'Bakery', 'BOX',
               1, 2, 0, 2, 200, 0, 0, 200"""
        )
        rows = self.sales("get_product_performance")
        self.assertEqual([r["uom_code"] for r in rows], ["BOX", "EA"])
        self.assertEqual((rows[1]["net_quantity"], rows[1]["net_line_sales_after_refund"]), (9, 80))

    def test_cash_variance_tolerance_counts_both_signs(self):
        self.db.execute(
            """CREATE TABLE rpt_cash_reconciliation AS
               SELECT 1 AS shift_id, 'S1' AS shift_code, 1 AS branch_id, 'Main' AS branch_name,
               DATE '2026-10-01' AS business_date, 'E1' AS employee_name, 'CLOSED' AS status,
               true AS has_counted_cash, 100 AS opening_float_amount, 200 AS total_cash_in_amount,
               0 AS total_cash_out_amount, 300 AS expected_closing_cash_amount,
               290 AS counted_closing_cash_amount, -10 AS cash_variance_amount,
               'SHORTAGE' AS variance_status, true AS counted_cash_is_independent
               UNION ALL SELECT 2,'S2',1,'Main',DATE '2026-10-02','E2','CLOSED',true,100,200,0,300,310,10,'SURPLUS',true
               UNION ALL SELECT 3,'S3',1,'Main',DATE '2026-10-02','E3','OPEN',false,100,200,0,300,NULL,NULL,NULL,false"""
        )
        self.assertEqual({r["cash_variance_amount"] for r in self.sales("get_cash_variances", tolerance=5.0)}, {-10, 10})
        self.assertEqual(self.sales("get_cash_variances", tolerance=10.0), [])

    def test_expiry_includes_the_horizon_day_and_ignores_empty_lots(self):
        self.db.execute(
            """CREATE TABLE rpt_inventory_position AS
               SELECT DATE '2026-10-01' AS as_of_date, 1 AS branch_id, 'MAIN' AS branch_code, 1 AS stock_item_id,
               'FLOUR' AS stock_item_code, 'Flour' AS stock_item_name, 'INGREDIENT' AS item_type,
               1 AS inventory_lot_id, 'L1' AS lot_code, 'G' AS uom_code, 100 AS book_quantity,
               100 AS available_quantity, 0 AS expired_quantity, DATE '2026-10-01' AS expiry_date,
               false AS is_negative_balance, false AS has_unknown_cost, 50 AS book_value
               UNION ALL SELECT DATE '2026-10-01',1,'MAIN',1,'FLOUR','Flour','INGREDIENT',2,'L2','G',20,20,0,DATE '2026-10-02',false,false,10
               UNION ALL SELECT DATE '2026-10-01',1,'MAIN',1,'FLOUR','Flour','INGREDIENT',3,'L3','G',10,10,0,DATE '2026-10-03',false,true,NULL
               UNION ALL SELECT DATE '2026-10-01',1,'MAIN',1,'FLOUR','Flour','INGREDIENT',4,'L4','G',-10,0,0,DATE '2026-10-01',true,false,-5"""
        )
        rows = self.report("get_inventory_expiry", reference_date="2026-10-02", days_ahead=0)
        self.assertEqual([(r["lot_code"], r["expiry_status"]) for r in rows], [("L1", "expired"), ("L2", "expiring_soon")])
        position = self.report("get_inventory_position")[0]
        self.assertEqual((position["book_quantity"], position["available_quantity"]), (120, 130))
        self.assertEqual((position["negative_lot_count"], position["unknown_cost_lot_count"]), (1, 1))
        self.assertEqual(self.report("get_inventory_position", branch_id=99), [])

    def test_production_attainment_uses_completed_batches_and_keeps_units_apart(self):
        self.db.execute(
            """CREATE TABLE rpt_daily_operations AS
               SELECT DATE '2026-10-01' AS business_date, 1 AS branch_id, 'EA' AS uom_code,
               1 AS completed_batch_count, 0 AS cancelled_batch_count, 10 AS attainment_planned_quantity,
               9 AS attainment_output_quantity, 1 AS waste_record_count, 1 AS waste_quantity,
               5 AS known_waste_value, 0 AS unknown_cost_waste_record_count
               UNION ALL SELECT DATE '2026-10-02',1,'EA',3,1,30,27,0,0,0,0
               UNION ALL SELECT DATE '2026-10-02',1,'G',0,0,NULL,NULL,1,500,NULL,1"""
        )
        rows = {r["uom_code"]: r for r in self.sales("get_production_waste_summary")}
        self.assertEqual((rows["EA"]["completed_batch_count"], rows["EA"]["output_attainment_pct"]), (4, 90))
        self.assertEqual(rows["G"]["waste_quantity"], 500)
        self.assertIsNone(rows["G"]["output_attainment_pct"])

    def test_procurement_backlog_lists_open_lines_and_can_keep_only_overdue(self):
        self.db.execute(
            """CREATE TABLE rpt_procurement_status AS
               SELECT 1 AS purchase_order_item_id, 1 AS purchase_order_id, 'PO1' AS po_number, 'ORDERED' AS po_status,
               'SUP1' AS supplier_code, 'Supplier' AS supplier_name, 1 AS branch_id, 'Flour' AS stock_item_name,
               'G' AS uom_code, 100 AS ordered_quantity, 20 AS received_quantity_in_ordered_uom, 80 AS open_quantity,
               false AS units_comparable, 'PARTIAL' AS receipt_status, 1 AS other_uom_receipt_line_count,
               DATE '2026-10-01' AS expected_date, true AS is_overdue, 1 AS days_overdue,
               1000 AS expected_line_value, 200 AS received_value, DATE '2026-10-02' AS as_of_date, true AS is_open
               UNION ALL SELECT 2,2,'PO2','ORDERED','SUP1','Supplier',1,'Flour','G',100,0,100,true,'OPEN',0,DATE '2026-10-05',false,0,1000,0,DATE '2026-10-02',true
               UNION ALL SELECT 3,3,'PO3','RECEIVED','SUP1','Supplier',1,'Flour','G',100,100,0,true,'COMPLETE',0,DATE '2026-09-01',false,0,1000,1000,DATE '2026-10-02',false"""
        )
        self.assertEqual([r["po_number"] for r in self.report("get_procurement_backlog")], ["PO1"])
        everything = self.report("get_procurement_backlog", overdue_only=False)
        self.assertEqual([r["po_number"] for r in everything], ["PO1", "PO2"])

    def test_branches_and_coverage(self):
        self.db.execute(
            """CREATE TABLE dim_branches AS
               SELECT 1 AS branch_id, 'MAIN' AS branch_code, 'Main' AS branch_name, true AS is_active, false AS is_deleted
               UNION ALL SELECT 2,'OLD','Old',false,true"""
        )
        self.assertEqual([r["branch_code"] for r in self.report("list_branches")], ["MAIN"])


if __name__ == "__main__":
    unittest.main()
