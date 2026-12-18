"""Seed isolated Warehouses, Portal Logins, and demo local purchases/sales for all Speedoz Dealer Points on motorcycle.xtra."""

from __future__ import annotations

import json

import frappe
from frappe.utils import today

from motoxtra.dealer import ensure_dealer_role


DEALER_POINTS_SEED = [
	{
		"point_name": "Speedoz Central Service Center (Mohakhali)",
		"dealer_customer": None,
		"warehouse_name": "Speedoz Central Dealer Store",
		"email": "central@dealer.moto",
		"password": "Speedoz@2026",
	},
	{
		"point_name": "Gen-Z Motors (Uttara 3S Centre)",
		"dealer_customer": "Gen-Z Motors",
		"warehouse_name": "Gen-Z Uttara Store",
		"email": "uttara@dealer.moto",
		"password": "Uttara@2026",
	},
	{
		"point_name": "Gen-Z Motors (Mymensingh 3S Centre)",
		"dealer_customer": "Gen-Z Motors",
		"warehouse_name": "Gen-Z Mymensingh Store",
		"email": "mymensingh@dealer.moto",
		"password": "Mymensingh@2026",
	},
	{
		"point_name": "Padma Motors (Dhaka 3S)",
		"dealer_customer": "Padma Motors",
		"warehouse_name": "Padma Motors Store",
		"email": "padma@dealer.moto",
		"password": "Padma@2026",
	},
	{
		"point_name": "Meghna Bikes (Narayanganj 3S)",
		"dealer_customer": "Meghna Bikes",
		"warehouse_name": "Meghna Bikes Store",
		"email": "meghna@dealer.moto",
		"password": "Meghna@2026",
	},
	{
		"point_name": "Jamuna Auto (Bogura 3S)",
		"dealer_customer": "Jamuna Auto",
		"warehouse_name": "Jamuna Auto Store",
		"email": "jamuna@dealer.moto",
		"password": "Jamuna@2026",
	},
	{
		"point_name": "Karnaphuli Motors (Chattogram 3S)",
		"dealer_customer": "Karnaphuli Motors",
		"warehouse_name": "Karnaphuli Motors Store",
		"email": "karnaphuli@dealer.moto",
		"password": "Karnaphuli@2026",
	},
	{
		"point_name": "Teesta Riders (Rangpur 3S)",
		"dealer_customer": "Teesta Riders",
		"warehouse_name": "Teesta Riders Store",
		"email": "teesta@dealer.moto",
		"password": "Teesta@2026",
	},
]


def run():
	frappe.set_user("Administrator")
	ensure_dealer_role()
	_portal_menu()
	company = frappe.db.get_value("Company", {}, "name") or "K7 Motors Bangladesh"
	abbr = frappe.get_cached_value("Company", company, "abbr") or "K7"

	for entry in DEALER_POINTS_SEED:
		wh = _ensure_warehouse(entry["warehouse_name"], company, abbr)
		_ensure_point_and_user(entry, wh)

	_seed_isolated_demo_transactions()
	frappe.db.commit()
	print("Multi-Dealer Point Logins & Isolated Stores ready:")
	for e in DEALER_POINTS_SEED:
		print(f"  {e['point_name']}: {e['email']} / {e['password']}")


def _ensure_warehouse(wh_name: str, company: str, abbr: str) -> str:
	full = f"{wh_name} - {abbr}"
	if frappe.db.exists("Warehouse", full):
		return full
	doc = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": wh_name, "company": company})
	doc.insert(ignore_permissions=True)
	return doc.name


def _portal_menu():
	ps = frappe.get_single("Portal Settings")
	wanted = [
		("Dealer Home", "/dealer", "Dealer"),
		("My Customers", "/dealer/customers", "Dealer"),
		("Sell / POS", "/dealer/sell", "Dealer"),
		("Parts & Bike Stock", "/dealer/inventory", "Dealer"),
		("Local Purchase", "/dealer/purchases", "Dealer"),
		("Service Jobs", "/dealer/services", "Dealer"),
		("Company Orders", "/dealer/orders", "Dealer"),
		("Accounts & Dues", "/dealer/invoices", "Dealer"),
	]
	existing = {r.route for r in (ps.menu or [])}
	changed = False
	for title, route, role in wanted:
		if route in existing:
			continue
		ps.append("menu", {"title": title, "route": route, "reference_doctype": "", "role": role, "enabled": 1})
		changed = True
	if changed:
		ps.save(ignore_permissions=True)


def _ensure_point_and_user(entry: dict, warehouse: str):
	email = entry["email"]
	password = entry["password"]
	dp_name = entry["point_name"]

	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
	else:
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": dp_name.split()[0],
				"last_name": "Dealer Point",
				"send_welcome_email": 0,
				"user_type": "Website User",
			}
		)
		user.insert(ignore_permissions=True)
		user.new_password = password
		user.save(ignore_permissions=True)

	roles = {r.role for r in user.roles}
	for role in ("Dealer", "Customer"):
		if role not in roles and frappe.db.exists("Role", role):
			user.add_roles(role)

	if frappe.db.exists("DocType", "Service Dealer Point") and frappe.db.exists("Service Dealer Point", dp_name):
		dp = frappe.get_doc("Service Dealer Point", dp_name)
		dp.service_warehouse = warehouse
		if entry["dealer_customer"] and frappe.db.exists("Customer", entry["dealer_customer"]):
			dp.dealer_customer = entry["dealer_customer"]
		linked = {r.user for r in (dp.portal_users or [])}
		if email not in linked:
			dp.append("portal_users", {"user": email})
		dp.save(ignore_permissions=True)

	if entry["dealer_customer"] and frappe.db.exists("Customer", entry["dealer_customer"]):
		cust = frappe.get_doc("Customer", entry["dealer_customer"])
		linked_c = {r.user for r in (cust.portal_users or [])}
		if email not in linked_c:
			cust.append("portal_users", {"user": email})
			cust.save(ignore_permissions=True)


def _seed_isolated_demo_transactions():
	from motoxtra.api.dealer_portal import (
		create_dealer_customer,
		create_local_purchase,
		create_retail_sale,
	)

	samples = [
		{
			"user": "padma@dealer.moto",
			"dp": "Padma Motors (Dhaka 3S)",
			"cust_name": "Md. Tareq Hossain (Padma)",
			"cust_mobile": "01715-101010",
			"sup_name": "Dhaka Genuine Parts Co.",
			"items": [("ENG-OIL-SYN10W40", 10, 950), ("FL-0210", 15, 220), ("BP-1102", 6, 620)],
			"sell_item": ("ENG-OIL-SYN10W40", 2, 1250),
		},
		{
			"user": "uttara@dealer.moto",
			"dp": "Gen-Z Motors (Uttara 3S Centre)",
			"cust_name": "Tahmid Hasan (Uttara)",
			"cust_mobile": "01818-202020",
			"sup_name": "Uttara Lubricants & Tools",
			"items": [("ENG-OIL-SYN10W40", 8, 960), ("AF-GR165", 5, 550), ("BP-REAR-165", 4, 600)],
			"sell_item": ("AF-GR165", 1, 780),
		},
	]

	prev_user = frappe.session.user
	try:
		for s in samples:
			if not frappe.db.exists("User", s["user"]) or not frappe.db.exists("Service Dealer Point", s["dp"]):
				continue
			if frappe.db.exists("Dealer Local Purchase", {"dealer_point": s["dp"]}):
				continue

			frappe.set_user(s["user"])
			c_res = create_dealer_customer(
				customer_name=s["cust_name"],
				mobile=s["cust_mobile"],
				address=s["dp"],
			)
			valid_lp = [
				{"item_code": ic, "qty": qty, "rate": rate}
				for ic, qty, rate in s["items"]
				if frappe.db.exists("Item", ic)
			]
			if valid_lp:
				create_local_purchase(
					local_supplier_name=s["sup_name"],
					items=json.dumps(valid_lp),
					purchase_date=today(),
					payment_mode="Cash",
					paid_amount=sum(r["qty"] * r["rate"] for r in valid_lp) - 500,
				)
			s_ic, s_qty, s_rate = s["sell_item"]
			if frappe.db.exists("Item", s_ic):
				create_retail_sale(
					items=json.dumps([{"item_code": s_ic, "qty": s_qty, "rate": s_rate}]),
					customer_id=c_res["name"],
					sale_date=today(),
					paid_amount=s_qty * s_rate,
				)
	finally:
		frappe.set_user(prev_user)
