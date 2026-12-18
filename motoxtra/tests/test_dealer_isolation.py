# Copyright (c) 2026, Aim Power Technology and Contributors
# See license.txt

from __future__ import annotations

import json

import frappe
from frappe.tests import IntegrationTestCase

from motoxtra.api.dealer_portal import (
	collect_retail_sale_due,
	create_dealer_customer,
	create_dealer_service_job,
	create_local_purchase,
	create_retail_sale,
	get_dashboard,
	list_dealer_customers,
	list_dealer_service_jobs,
	list_local_purchases,
	list_orders,
	list_parts_and_local_inventory,
	list_retail_sales_v2,
	pay_local_purchase_due,
	place_order,
)


class TestDealerIsolation(IntegrationTestCase):
	"""Verify strict per-dealer-point isolation across customers, inventory, local purchases, sales & service."""

	def test_multi_dealer_point_strict_isolation(self):
		prev = frappe.session.user
		try:
			# 1. Padma Motors creates its own customer, local purchase, retail sale & service
			frappe.set_user("padma@dealer.moto")
			p_dash = get_dashboard()
			self.assertEqual(p_dash["dealer_point"], "Padma Motors (Dhaka 3S)")

			p_cust = create_dealer_customer("Padma Exclusive Buyer", "01711999111")
			p_lp = create_local_purchase(
				local_supplier_name="Padma Only Supplier",
				items=json.dumps([{"item_code": "FL-0210", "qty": 4, "rate": 250}]),
				paid_amount=600,
			)
			self.assertEqual(p_lp["due_amount"], 400.0)

			p_sale = create_retail_sale(
				items=json.dumps([{"item_code": "FL-0210", "qty": 1, "rate": 350}]),
				customer_id=p_cust["name"],
				paid_amount=200,
			)
			self.assertEqual(p_sale["due_amount"], 150.0)

			p_srv = create_dealer_service_job(
				vehicle_item="GPX-DEMON-GR165R",
				current_mileage=1500,
				service_type="Paid Service",
				customer_id=p_cust["name"],
				labor_charge=500,
			)
			self.assertEqual(p_srv["dealer_point"], "Padma Motors (Dhaka 3S)")

			# 2. Switch to Gen-Z Uttara 3S Centre — MUST NOT see any of Padma's data!
			frappe.set_user("uttara@dealer.moto")
			u_dash = get_dashboard()
			self.assertEqual(u_dash["dealer_point"], "Gen-Z Motors (Uttara 3S Centre)")

			u_cust_names = {c["name"] for c in list_dealer_customers()}
			self.assertNotIn(p_cust["name"], u_cust_names)

			u_lp_names = {x["name"] for x in list_local_purchases()}
			self.assertNotIn(p_lp["name"], u_lp_names)

			u_sale_names = {x["name"] for x in list_retail_sales_v2()}
			self.assertNotIn(p_sale["name"], u_sale_names)

			u_srv_names = {x["name"] for x in list_dealer_service_jobs()}
			self.assertNotIn(p_srv["name"], u_srv_names)

			u_inv = list_parts_and_local_inventory()
			self.assertTrue(u_inv["warehouse"].startswith("Gen-Z Uttara Store"))
			self.assertNotEqual(u_inv["warehouse"], p_dash["warehouse"])

			# 3. Cross-dealer write/action tampering MUST raise PermissionError
			with self.assertRaises(frappe.PermissionError):
				collect_retail_sale_due(p_sale["name"], 50)

			with self.assertRaises(frappe.PermissionError):
				pay_local_purchase_due(p_lp["name"], 50)

			with self.assertRaises(frappe.PermissionError):
				create_retail_sale(
					items=json.dumps([{"item_code": "FL-0210", "qty": 1, "rate": 350}]),
					customer_id=p_cust["name"],
					paid_amount=350,
				)

			# 4. Dealer Point places Company Order -> saved as Draft (docstatus=0) for Main Company to submit
			u_order = place_order(json.dumps([{"item_code": "FL-0210", "qty": 2, "rate": 350}]))
			self.assertEqual(u_order["docstatus"], 0)
			self.assertEqual(u_order["status"], "Draft")
			self.assertEqual(frappe.db.get_value("Sales Order", u_order["name"], "docstatus"), 0)

			# Order items visible in list_orders
			u_orders = {o["name"]: o for o in list_orders(limit=20)}
			self.assertIn(u_order["name"], u_orders)
			self.assertEqual(len(u_orders[u_order["name"]]["items"]), 1)
			self.assertEqual(u_orders[u_order["name"]]["items"][0]["item_code"], "FL-0210")

			# 5. Main Company submits Sales Order & delivers via Delivery Note -> stock auto-received in Uttara Store
			so_doc = frappe.get_doc("Sales Order", u_order["name"])
			frappe.set_user("Administrator")
			so_doc.flags.ignore_permissions = True
			so_doc.submit()
			frappe.get_doc(
				{
					"doctype": "Stock Entry",
					"stock_entry_type": "Material Receipt",
					"company": so_doc.company,
					"posting_date": so_doc.transaction_date,
					"to_warehouse": so_doc.set_warehouse,
					"items": [
						{
							"item_code": "FL-0210",
							"qty": 2,
							"t_warehouse": so_doc.set_warehouse,
							"basic_rate": 180,
						}
					],
				}
			).insert(ignore_permissions=True).submit()
			before_qty = flt_qty(u_dash["warehouse"], "FL-0210")
			dn = frappe.get_doc(
				{
					"doctype": "Delivery Note",
					"company": so_doc.company,
					"customer": so_doc.customer,
					"posting_date": so_doc.transaction_date,
					"set_warehouse": so_doc.set_warehouse,
					"items": [
						{
							"item_code": "FL-0210",
							"qty": 2,
							"rate": 350,
							"warehouse": so_doc.set_warehouse,
							"against_sales_order": so_doc.name,
							"so_detail": so_doc.items[0].name,
							"allow_zero_valuation_rate": 1,
						}
					],
				}
			)
			dn.insert(ignore_permissions=True)
			dn.submit()
			after_qty = flt_qty(u_dash["warehouse"], "FL-0210")
			self.assertEqual(after_qty, before_qty + 2.0)

			frappe.set_user("uttara@dealer.moto")
			u_orders_after = {o["name"]: o for o in list_orders(limit=20)}
			self.assertTrue(u_orders_after[u_order["name"]]["stock_received"])
		finally:
			frappe.set_user(prev)


def flt_qty(warehouse: str, item_code: str) -> float:
	return float(frappe.db.get_value("Bin", {"warehouse": warehouse, "item_code": item_code}, "actual_qty") or 0.0)
