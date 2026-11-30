"""Opt-in check of every report against the running DBHub and Cube, through an SSM port forward.

Needs `langchain-mcp-adapters` (the agent's virtualenv has it). The reports answer from live data, so the check
compares totals between reports rather than fixed numbers.
"""
import argparse
import asyncio
import json
from decimal import Decimal

from langchain_mcp_adapters.client import MultiServerMCPClient

TOLERANCE = Decimal("0.01")


def day(value):
    return str(value)[:10]


async def check(url):
    client = MultiServerMCPClient({"dbhub": {"transport": "http", "url": url}})
    tools = {t.name: t for t in await client.get_tools()}

    async def call(name, **args):
        result = await tools[name].ainvoke(args)
        text = next(item["text"] for item in result if item.get("type") == "text")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            raise AssertionError(f"{name}: DBHub answered with text, not JSON: {text[:300]}") from None
        if payload.get("success") is not True:
            raise AssertionError(f"{name}: {payload}")
        statements = payload["data"]["statements"]
        assert not any(s.get("truncated") for s in statements), f"{name} truncated"
        rows = [row for statement in statements for row in statement["rows"]]
        print(f"{name}: OK ({len(rows)} rows)")
        return rows

    def near(actual, expected, label):
        assert abs(Decimal(str(actual)) - Decimal(str(expected))) < TOLERANCE, (label, actual, expected)

    branches = await call("list_branches")
    coverage = {r["dataset"]: r for r in await call("get_reporting_coverage")}
    sales = coverage["sales"]
    assert sales["first_date"] and sales["last_date"], "Build the sales mart first"
    dates = {"start_date": day(sales["first_date"]), "end_date": day(sales["last_date"])}

    summary = (await call("get_sales_summary", **dates))[0]
    by_branch = await call("get_branch_performance", **dates)
    by_channel = await call("get_channel_performance", **dates)
    segments = await call("get_customer_purchase_segments", **dates)
    trend = await call("get_sales_trend", **dates)
    for metric in ("order_count", "receipt_revenue", "net_revenue_after_refund"):
        for name, rows in (("branch", by_branch), ("channel", by_channel), ("trend", trend)):
            near(sum(Decimal(str(r[metric])) for r in rows), summary[metric], f"{name}.{metric}")
    near(sum(Decimal(str(r["order_count"])) for r in segments), summary["order_count"], "segments.order_count")

    await call("get_sales_comparison", **dates, previous_start_date=dates["start_date"],
               previous_end_date=dates["end_date"])
    await call("get_product_performance", **dates)
    await call("get_sales_with_weather", **dates)
    await call("get_production_waste_summary", **dates)
    await call("get_cash_variances", **dates)
    await call("get_cash_variances", **dates, tolerance=1000.0)

    reference = day(coverage["inventory_snapshot"]["last_date"])
    await call("get_inventory_position")
    await call("get_inventory_expiry", reference_date=reference)
    await call("get_procurement_backlog")
    await call("get_procurement_backlog", overdue_only=False)

    # A branch filter keeps its own totals and an unknown branch answers nothing.
    # PostgreSQL bigint columns come back as strings; the parameter is an integer.
    branch_id = int(by_branch[0]["branch_id"])
    scoped = (await call("get_sales_summary", **dates, branch_id=branch_id))[0]
    near(scoped["receipt_revenue"], by_branch[0]["receipt_revenue"], "scoped receipt_revenue")
    assert await call("get_sales_summary", **dates, branch_id=-1) == []
    assert await call("get_sales_summary", start_date="1900-01-01", end_date="1900-01-01") == []
    assert {b["branch_id"] for b in branches} >= {r["branch_id"] for r in by_branch}

    # A one-day range must not include the following day.
    first = day(sales["first_date"])
    one_day = await call("get_sales_summary", start_date=first, end_date=first)
    expected = next(r["receipt_revenue"] for r in trend if day(r["business_date"]) == first)
    near(one_day[0]["receipt_revenue"], expected, "one-day receipt_revenue")
    print("PASS: 15 reports, defaults, filters, date boundary and totals across reports")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8081/mcp")
    asyncio.run(check(parser.parse_args().url))
