"""Multi-dealer-point portal APIs — strict per-dealer isolation for customers, sales, stock, local purchases, service & accounts."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, today

from motoxtra.dealer import require_dealer_context


def _company(customer: str | None = None, warehouse: str | None = None):
	if warehouse:
		co = frappe.db.get_value("Warehouse", warehouse, "company")
		if co:
			return co
	if customer:
		co = frappe.db.get_value("Sales Invoice", {"customer": customer, "docstatus": 1}, "company")
		if co:
			return co
		co = frappe.db.get_value("Customer Credit Limit", {"parent": customer}, "company")
		if co:
			return co
	return (
		frappe.defaults.get_user_default("Company")
		or frappe.db.get_single_value("Global Defaults", "default_company")
		or frappe.db.get_value("Company", {}, "name")
	)


def cint_limit(n):
	try:
		n = int(n)
	except Exception:
		n = 30
	return max(1, min(n, 200))


def _dealer_serial_filters(ctx) -> dict:
	"""Strict filter for motorcycles belonging ONLY to this dealer point."""
	if ctx.dealer_customer:
		return {"customer": ctx.dealer_customer}
	if ctx.warehouse:
		return {"warehouse": ctx.warehouse}
	return {"name": ["=", "__none__"]}


def _assert_dealer_customer_ownership(ctx, customer_id: str) -> str:
	if not frappe.db.exists("Customer", customer_id):
		frappe.throw(_("কাস্টমার পাওয়া যায়নি: {0}").format(customer_id))
	owner_dp = frappe.db.get_value("Customer", customer_id, "created_by_dealer_point")
	if owner_dp == ctx.dealer_point:
		return customer_id
	# Also allow if registered by this dealer point / dealer
	if frappe.db.exists(
		"Dealer Customer Registration",
		{"end_customer": customer_id, "dealer_point": ctx.dealer_point},
	):
		return customer_id
	if ctx.dealer_customer and frappe.db.exists(
		"Dealer Customer Registration",
		{"end_customer": customer_id, "dealer": ctx.dealer_customer},
	):
		return customer_id
	frappe.throw(_("এই কাস্টমার আপনার ডিলার পয়েন্টের অন্তর্ভুক্ত নয়"), frappe.PermissionError)


@frappe.whitelist()
def get_dashboard():
	"""Strictly isolated per-dealer-point dashboard snapshot."""
	ctx = require_dealer_context()
	dealer_cust = ctx.dealer_customer
	dp = ctx.dealer_point
	wh = ctx.warehouse
	company = _company(dealer_cust, wh)

	# 1. Company Purchases & Credit (Sales Invoice / Order from Brand Company to this Dealer)
	if dealer_cust:
		purchase = frappe.db.sql(
			"""
			SELECT
				count(*) as invoice_count,
				ifnull(sum(grand_total), 0) as purchase_value,
				ifnull(sum(outstanding_amount), 0) as balance_due
			FROM `tabSales Invoice`
			WHERE customer=%s AND docstatus=1
			""",
			dealer_cust,
			as_dict=True,
		)[0]
		open_orders = frappe.db.count(
			"Sales Order",
			{
				"customer": dealer_cust,
				"docstatus": ["in", [0, 1]],
				"status": ["not in", ["Completed", "Closed", "Cancelled"]],
			},
		)
		order_value = (
			frappe.db.sql(
				"SELECT ifnull(sum(grand_total), 0) FROM `tabSales Order` WHERE customer=%s AND docstatus=1",
				dealer_cust,
			)[0][0]
			or 0
		)
		bikes_purchased = (
			frappe.db.sql(
				"""
				SELECT ifnull(sum(sii.qty), 0)
				FROM `tabSales Invoice Item` sii
				JOIN `tabSales Invoice` si ON si.name = sii.parent AND si.docstatus = 1
				JOIN `tabItem` i ON i.name = sii.item_code
				WHERE si.customer = %s AND ifnull(i.has_serial_no, 0) = 1
				""",
				dealer_cust,
			)[0][0]
			or 0
		)
		credit = (
			frappe.db.get_value(
				"Customer Credit Limit", {"parent": dealer_cust, "company": company}, "credit_limit"
			)
			or 0
		)
		invoices = frappe.get_all(
			"Sales Invoice",
			filters={"customer": dealer_cust, "docstatus": 1},
			fields=["name", "grand_total", "outstanding_amount", "posting_date", "status"],
			order_by="posting_date desc",
			limit=8,
		)
	else:
		purchase = frappe._dict({"invoice_count": 0, "purchase_value": 0, "balance_due": 0})
		open_orders = 0
		order_value = 0
		bikes_purchased = 0
		credit = 0
		invoices = []

	# 2. Bikes on hand (strictly this dealer)
	stock_rows = []
	if dealer_cust:
		stock_rows = frappe.db.sql(
			"""
			SELECT sn.item_code, i.item_name, i.item_group, count(*) as qty
			FROM `tabSerial No` sn
			LEFT JOIN `tabItem` i ON i.name = sn.item_code
			WHERE sn.customer = %s
			GROUP BY sn.item_code, i.item_name, i.item_group
			ORDER BY qty DESC
			""",
			dealer_cust,
			as_dict=True,
		)
	stock_qty = sum(int(r.qty or 0) for r in stock_rows)

	# 3. Parts & Local Products Stock (strictly this Dealer Point's Warehouse)
	parts_stats = frappe._dict({"skus": 0, "total_qty": 0.0, "stock_value": 0.0})
	low_stock_parts = []
	if wh:
		ps = frappe.db.sql(
			"""
			SELECT
				count(*) as skus,
				ifnull(sum(b.actual_qty), 0) as total_qty,
				ifnull(sum(b.stock_value), 0) as stock_value
			FROM `tabBin` b
			JOIN `tabItem` i ON i.name = b.item_code
			WHERE b.warehouse = %s AND ifnull(i.has_serial_no, 0) = 0 AND b.actual_qty > 0
			""",
			wh,
			as_dict=True,
		)
		if ps:
			parts_stats = ps[0]
		low_stock_parts = frappe.db.sql(
			"""
			SELECT b.item_code, i.item_name, i.item_group, b.actual_qty, b.valuation_rate
			FROM `tabBin` b
			JOIN `tabItem` i ON i.name = b.item_code
			WHERE b.warehouse = %s AND ifnull(i.has_serial_no, 0) = 0
			ORDER BY b.actual_qty ASC, i.item_name ASC
			LIMIT 8
			""",
			wh,
			as_dict=True,
		)

	# 4. Isolated Retail Sales & Customers & Local Purchases & Service Jobs
	customers_count = len(list_dealer_customers())

	retail_stats = frappe._dict({"count": 0, "total": 0.0, "paid": 0.0, "due": 0.0})
	recent_retail_sales = []
	if frappe.db.exists("DocType", "Dealer Retail Sale"):
		rs = frappe.db.sql(
			"""
			SELECT
				count(*) as count,
				ifnull(sum(grand_total), 0) as total,
				ifnull(sum(paid_amount), 0) as paid,
				ifnull(sum(due_amount), 0) as due
			FROM `tabDealer Retail Sale`
			WHERE dealer_point = %s
			""",
			dp,
			as_dict=True,
		)
		if rs:
			retail_stats = rs[0]
		recent_retail_sales = frappe.get_all(
			"Dealer Retail Sale",
			filters={"dealer_point": dp},
			fields=["name", "sale_date", "customer_name", "customer_mobile", "grand_total", "paid_amount", "due_amount", "payment_status"],
			order_by="sale_date desc, creation desc",
			limit=8,
		)

	reg_count = 0
	sales_recent = []
	if frappe.db.exists("DocType", "Dealer Customer Registration"):
		reg_filters = {"dealer_point": dp}
		reg_count = frappe.db.count("Dealer Customer Registration", reg_filters)
		if not reg_count and dealer_cust:
			reg_count = frappe.db.count("Dealer Customer Registration", {"dealer": dealer_cust, "dealer_point": ["is", "not set"]})
		sales_recent = frappe.get_all(
			"Dealer Customer Registration",
			filters={"dealer_point": dp},
			fields=["name", "registration_date", "end_customer", "chassis_no", "item_code", "mobile"],
			order_by="registration_date desc",
			limit=8,
		)

	lp_stats = frappe._dict({"count": 0, "total": 0.0, "paid": 0.0, "due": 0.0})
	recent_purchases = []
	if frappe.db.exists("DocType", "Dealer Local Purchase"):
		lp = frappe.db.sql(
			"""
			SELECT
				count(*) as count,
				ifnull(sum(grand_total), 0) as total,
				ifnull(sum(paid_amount), 0) as paid,
				ifnull(sum(due_amount), 0) as due
			FROM `tabDealer Local Purchase`
			WHERE dealer_point = %s
			""",
			dp,
			as_dict=True,
		)
		if lp:
			lp_stats = lp[0]
		recent_purchases = frappe.get_all(
			"Dealer Local Purchase",
			filters={"dealer_point": dp},
			fields=["name", "purchase_date", "local_supplier_name", "grand_total", "paid_amount", "due_amount", "payment_status"],
			order_by="purchase_date desc, creation desc",
			limit=8,
		)

	service_open = 0
	service_total = 0
	recent_jobs = []
	if frappe.db.exists("DocType", "Workshop Job Card"):
		service_total = frappe.db.count("Workshop Job Card", {"dealer_point": dp})
		service_open = frappe.db.count(
			"Workshop Job Card", {"dealer_point": dp, "status": ["in", ["Open", "In Progress", "Washing", "Ready"]]}
		)
		recent_jobs = frappe.get_all(
			"Workshop Job Card",
			filters={"dealer_point": dp},
			fields=["name", "posting_date", "vehicle_model", "chassis_no", "current_owner_name", "service_type", "status", "grand_total"],
			order_by="posting_date desc, creation desc",
			limit=6,
		)

	all_points = []
	if frappe.session.user == "Administrator" and frappe.db.exists("DocType", "Service Dealer Point"):
		all_points = frappe.get_all(
			"Service Dealer Point",
			filters={"is_active": 1},
			fields=["name", "point_name", "city_district", "point_type"],
			order_by="point_name asc",
		)

	return {
		"dealer_point": dp,
		"point_name": ctx.point_name,
		"point_type": ctx.point_type,
		"city_district": ctx.city_district,
		"warehouse": wh,
		"customer": dealer_cust,
		"customer_name": ctx.dealer_name,
		"is_admin": frappe.session.user == "Administrator",
		"all_dealer_points": all_points,
		"customers_count": customers_count,
		"purchase": {
			"invoice_count": int(purchase.invoice_count or 0),
			"purchase_value": flt(purchase.purchase_value),
			"balance_due": flt(purchase.balance_due),
			"open_orders": open_orders,
			"order_value": flt(order_value),
			"bikes_purchased": int(bikes_purchased or 0),
		},
		"local_purchase": {
			"count": int(lp_stats.count or 0),
			"total": flt(lp_stats.total),
			"paid": flt(lp_stats.paid),
			"due": flt(lp_stats.due),
			"recent": recent_purchases,
		},
		"retail_sales": {
			"count": int(retail_stats.count or 0),
			"total": flt(retail_stats.total),
			"paid": flt(retail_stats.paid),
			"due": flt(retail_stats.due),
			"recent": recent_retail_sales,
		},
		"sales": {
			"units_sold": reg_count,
			"recent": sales_recent,
		},
		"inventory": {
			"units_on_hand": stock_qty,
			"by_model": stock_rows,
			"parts_skus": int(parts_stats.skus or 0),
			"parts_qty": flt(parts_stats.total_qty),
			"parts_value": flt(parts_stats.stock_value),
			"low_stock_parts": low_stock_parts,
		},
		"service": {
			"total": service_total,
			"open": service_open,
			"recent": recent_jobs,
		},
		"credit_limit": flt(credit),
		"credit_used_pct": round(flt(purchase.balance_due) / flt(credit) * 100, 1) if flt(credit) else 0,
		"open_orders": open_orders,
		"balance_due": flt(purchase.balance_due),
		"recent_invoices": invoices,
	}


@frappe.whitelist()
def list_dealer_customers(q: str = "", limit: int = 100):
	"""Return ONLY customers created or registered by this exact Dealer Point."""
	ctx = require_dealer_context()
	dp = ctx.dealer_point
	search = (q or "").strip()

	params: list = [dp]
	cond_extra = ""
	if search:
		like = f"%{search}%"
		cond_extra = " AND (c.customer_name LIKE %s OR ifnull(c.mobile_no, '') LIKE %s)"
		params.extend([like, like])

	rows = frappe.db.sql(
		f"""
		SELECT
			c.name,
			c.customer_name,
			c.mobile_no,
			c.email_id,
			c.primary_address,
			c.tax_id,
			c.creation,
			(SELECT count(*) FROM `tabDealer Retail Sale` drs WHERE drs.customer = c.name AND drs.dealer_point = %s) as sales_count,
			(SELECT ifnull(sum(drs.grand_total), 0) FROM `tabDealer Retail Sale` drs WHERE drs.customer = c.name AND drs.dealer_point = %s) as total_bought,
			(SELECT ifnull(sum(drs.due_amount), 0) FROM `tabDealer Retail Sale` drs WHERE drs.customer = c.name AND drs.dealer_point = %s) as total_due
		FROM `tabCustomer` c
		WHERE c.created_by_dealer_point = %s
		{cond_extra}
		ORDER BY c.modified DESC
		LIMIT %s
		""",
		(dp, dp, dp, dp, *params[1:], cint_limit(limit)),
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def create_dealer_customer(
	customer_name: str,
	mobile: str = "",
	address: str = "",
	email: str = "",
	nid_or_note: str = "",
):
	"""Create an isolated end-customer owned strictly by the logged-in Dealer Point."""
	ctx = require_dealer_context()
	cname = (customer_name or "").strip()
	mob = (mobile or "").strip()
	if not cname:
		frappe.throw(_("কাস্টমারের নাম লিখুন"))

	# Check if THIS dealer point already created this customer
	existing = None
	if mob:
		existing = frappe.db.get_value(
			"Customer",
			{"created_by_dealer_point": ctx.dealer_point, "mobile_no": mob},
			"name",
		)
	if not existing:
		existing = frappe.db.get_value(
			"Customer",
			{"created_by_dealer_point": ctx.dealer_point, "customer_name": cname},
			"name",
		)
	if existing:
		if address or email or mob:
			doc = frappe.get_doc("Customer", existing)
			if mob:
				doc.mobile_no = mob
			if email:
				doc.email_id = email
			if address:
				doc.primary_address = address
			if nid_or_note:
				doc.tax_id = nid_or_note
			doc.save(ignore_permissions=True)
		return {"name": existing, "customer_name": cname, "mobile_no": mob, "created": False}

	# Avoid clashing with another dealer's customer having identical display name
	unique_name = cname
	if frappe.db.exists("Customer", unique_name):
		suffix = mob[-4:] if len(mob) >= 4 else frappe.generate_hash(length=4).upper()
		unique_name = f"{cname} ({suffix})"

	grp = "Individual" if frappe.db.exists("Customer Group", "Individual") else "All Customer Groups"
	ter = ctx.city_district if (ctx.city_district and frappe.db.exists("Territory", ctx.city_district)) else "All Territories"

	cust = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": unique_name,
			"customer_type": "Individual",
			"customer_group": grp,
			"territory": ter,
			"mobile_no": mob or None,
			"email_id": (email or "").strip() or None,
			"primary_address": (address or "").strip() or None,
			"tax_id": (nid_or_note or "").strip() or None,
			"created_by_dealer_point": ctx.dealer_point,
			"created_by_dealer": ctx.dealer_customer,
		}
	)
	cust.insert(ignore_permissions=True)
	if unique_name != cname:
		cust.db_set("customer_name", cname, update_modified=False)

	return {"name": cust.name, "customer_name": cname, "mobile_no": mob, "created": True}


@frappe.whitelist()
def list_inventory(limit: int = 100):
	"""Serialized motorcycles currently with this dealer."""
	ctx = require_dealer_context()
	rows = frappe.get_all(
		"Serial No",
		filters=_dealer_serial_filters(ctx),
		fields=["name", "item_code", "status", "warehouse", "customer"],
		order_by="item_code, name",
		limit=cint_limit(limit),
	)
	codes = list({r.get("item_code") for r in rows if r.get("item_code")})
	rate_map = {}
	if codes:
		for it in frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "item_name", "standard_rate"]):
			rate_map[it.name] = it
	for r in rows:
		info = rate_map.get(r.get("item_code")) or {}
		r["item_name"] = info.get("item_name") or r.get("item_code")
		r["standard_rate"] = flt(info.get("standard_rate"))
	return rows


@frappe.whitelist()
def list_parts_and_local_inventory(q: str = "", item_group: str = ""):
	"""Return ONLY this dealer point's bikes (Serial No) + parts & local products stock (Warehouse Bin)."""
	ctx = require_dealer_context()
	search = (q or "").strip()
	bikes = list_inventory(limit=200)
	if search:
		ql = search.lower()
		bikes = [
			b for b in bikes
			if ql in (b.get("name") or "").lower() or ql in (b.get("item_code") or "").lower()
		]

	parts_rows = []
	if ctx.warehouse:
		params = [ctx.warehouse]
		extra = ""
		if item_group:
			extra += " AND i.item_group = %s"
			params.append(item_group)
		if search:
			like = f"%{search}%"
			extra += " AND (b.item_code LIKE %s OR i.item_name LIKE %s OR ifnull(i.oem_part_no, '') LIKE %s)"
			params.extend([like, like, like])

		parts_rows = frappe.db.sql(
			f"""
			SELECT
				b.item_code,
				i.item_name,
				i.item_group,
				i.stock_uom,
				ifnull(i.oem_part_no, '') as oem_part_no,
				b.actual_qty,
				ifnull(NULLIF(b.valuation_rate, 0), i.valuation_rate) as cost_rate,
				i.standard_rate as selling_rate,
				b.stock_value,
				b.warehouse
			FROM `tabBin` b
			JOIN `tabItem` i ON i.name = b.item_code
			WHERE b.warehouse = %s AND ifnull(i.has_serial_no, 0) = 0
			{extra}
			ORDER BY b.actual_qty DESC, i.item_name ASC
			LIMIT 300
			""",
			params,
			as_dict=True,
		)

	return {
		"dealer_point": ctx.dealer_point,
		"warehouse": ctx.warehouse,
		"bikes": bikes,
		"parts": parts_rows,
	}


@frappe.whitelist()
def list_local_purchases(limit: int = 50):
	"""Return ONLY local purchases made by this Dealer Point."""
	ctx = require_dealer_context()
	if not frappe.db.exists("DocType", "Dealer Local Purchase"):
		return []
	rows = frappe.get_all(
		"Dealer Local Purchase",
		filters={"dealer_point": ctx.dealer_point},
		fields=[
			"name",
			"purchase_date",
			"local_supplier_name",
			"supplier_mobile",
			"supplier_invoice_no",
			"payment_mode",
			"grand_total",
			"paid_amount",
			"due_amount",
			"payment_status",
			"stock_entry",
		],
		order_by="purchase_date desc, creation desc",
		limit=cint_limit(limit),
	)
	for r in rows:
		r["items"] = frappe.get_all(
			"Dealer Local Purchase Item",
			filters={"parent": r["name"]},
			fields=["item_code", "item_name", "item_group", "qty", "rate", "amount"],
			order_by="idx asc",
		)
	return rows


@frappe.whitelist()
def create_local_product_item(
	item_name: str,
	item_group: str = "Spare Parts",
	standard_rate: float = 0,
	valuation_rate: float = 0,
	stock_uom: str = "Nos",
	oem_part_no: str = "",
):
	"""Allow a Dealer Point to add a local spare part / oil / accessory SKU to stock."""
	require_dealer_context()
	name = (item_name or "").strip()
	if not name:
		frappe.throw(_("প্রোডাক্টের নাম লিখুন"))

	existing = frappe.db.get_value("Item", {"item_name": name}, "name")
	if existing:
		return {"name": existing, "item_name": name, "item_group": item_group}

	code = "LOC-" + frappe.generate_hash(length=6).upper()
	grp = item_group if frappe.db.exists("Item Group", item_group) else "All Item Groups"
	uom = stock_uom if frappe.db.exists("UOM", stock_uom) else "Nos"
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": name,
			"item_group": grp,
			"stock_uom": uom,
			"is_stock_item": 1,
			"has_serial_no": 0,
			"is_purchase_item": 1,
			"is_sales_item": 1,
			"standard_rate": flt(standard_rate),
			"valuation_rate": flt(valuation_rate) or flt(standard_rate),
			"oem_part_no": (oem_part_no or "").strip() or None,
		}
	)
	item.insert(ignore_permissions=True)
	return {"name": item.name, "item_name": item.item_name, "item_group": item.item_group, "standard_rate": item.standard_rate}


@frappe.whitelist()
def create_local_purchase(
	local_supplier_name: str,
	items: str | list,
	purchase_date: str | None = None,
	supplier_mobile: str = "",
	supplier_invoice_no: str = "",
	payment_mode: str = "Cash",
	paid_amount: float = 0,
	remarks: str = "",
):
	"""Record local purchase of parts/lubricants/accessories & receive directly into this Dealer Point's Warehouse."""
	ctx = require_dealer_context()
	if not ctx.warehouse:
		frappe.throw(_("এই ডিলার পয়েন্টের সাথে কোনো Warehouse সেট করা নেই"))

	sup = (local_supplier_name or "").strip()
	if not sup:
		frappe.throw(_("সাপ্লায়ার / দোকানের নাম লিখুন"))

	if isinstance(items, str):
		items = json.loads(items or "[]")
	if not items:
		frappe.throw(_("কমপক্ষে একটি প্রোডাক্ট যোগ করুন"))

	doc = frappe.get_doc(
		{
			"doctype": "Dealer Local Purchase",
			"dealer_point": ctx.dealer_point,
			"dealer_customer": ctx.dealer_customer,
			"warehouse": ctx.warehouse,
			"purchase_date": purchase_date or today(),
			"local_supplier_name": sup,
			"supplier_mobile": (supplier_mobile or "").strip(),
			"supplier_invoice_no": (supplier_invoice_no or "").strip(),
			"payment_mode": payment_mode or "Cash",
			"paid_amount": flt(paid_amount),
			"remarks": (remarks or "").strip(),
			"items": [],
		}
	)

	for row in items:
		code = (row.get("item_code") or "").strip()
		qty = flt(row.get("qty"))
		rate = flt(row.get("rate"))
		if not code or qty <= 0:
			continue
		if cint(frappe.db.get_value("Item", code, "has_serial_no")):
			frappe.throw(_("লোকাল পারচেজে সিরিয়ালযুক্ত গাড়ি যোগ করা যাবে না: {0}").format(code))
		doc.append("items", {"item_code": code, "qty": qty, "rate": rate})

	if not doc.items:
		frappe.throw(_("বৈধ প্রোডাক্ট ও পরিমাণ দিন"))

	doc.insert(ignore_permissions=True)
	doc.post_to_stock()
	return {
		"name": doc.name,
		"grand_total": doc.grand_total,
		"due_amount": doc.due_amount,
		"stock_entry": doc.stock_entry,
	}


@frappe.whitelist()
def pay_local_purchase_due(purchase_name: str, amount: float):
	"""Settle local supplier due strictly for a purchase owned by this Dealer Point."""
	ctx = require_dealer_context()
	doc = frappe.get_doc("Dealer Local Purchase", purchase_name)
	if doc.dealer_point != ctx.dealer_point:
		frappe.throw(_("অন্য ডিলারের হিসাব পরিবর্তন করার অনুমতি নেই"), frappe.PermissionError)
	add_amt = flt(amount)
	if add_amt <= 0:
		frappe.throw(_("বৈধ টাকার পরিমাণ দিন"))
	doc.paid_amount = flt(doc.paid_amount) + add_amt
	doc.save(ignore_permissions=True)
	return {"name": doc.name, "paid_amount": doc.paid_amount, "due_amount": doc.due_amount, "payment_status": doc.payment_status}


@frappe.whitelist()
def list_retail_sales(limit: int = 50):
	"""End-customer bike registrations owned strictly by this Dealer Point."""
	ctx = require_dealer_context()
	if not frappe.db.exists("DocType", "Dealer Customer Registration"):
		return []
	return frappe.get_all(
		"Dealer Customer Registration",
		filters={"dealer_point": ctx.dealer_point},
		fields=["name", "registration_date", "end_customer", "chassis_no", "item_code", "mobile"],
		order_by="registration_date desc",
		limit=cint_limit(limit),
	)


@frappe.whitelist()
def list_retail_sales_v2(limit: int = 50):
	"""Dealer POS retail sales (bikes, spare parts & local products) strictly for this Dealer Point."""
	ctx = require_dealer_context()
	if not frappe.db.exists("DocType", "Dealer Retail Sale"):
		return []
	rows = frappe.get_all(
		"Dealer Retail Sale",
		filters={"dealer_point": ctx.dealer_point},
		fields=[
			"name",
			"sale_date",
			"customer",
			"customer_name",
			"customer_mobile",
			"payment_mode",
			"grand_total",
			"paid_amount",
			"due_amount",
			"payment_status",
			"stock_entry",
		],
		order_by="sale_date desc, creation desc",
		limit=cint_limit(limit),
	)
	for r in rows:
		r["items"] = frappe.get_all(
			"Dealer Retail Sale Item",
			filters={"parent": r["name"]},
			fields=["item_code", "item_name", "chassis_no", "qty", "rate", "amount"],
			order_by="idx asc",
		)
	return rows


@frappe.whitelist()
def create_retail_sale(
	items: str | list,
	customer_id: str = "",
	new_customer_name: str = "",
	new_customer_mobile: str = "",
	new_customer_address: str = "",
	sale_date: str | None = None,
	discount_amount: float = 0,
	paid_amount: float | None = None,
	payment_mode: str = "Cash",
	remarks: str = "",
):
	"""Sell motorcycle (with chassis registration) and/or parts & local products exclusively from this Dealer Point."""
	ctx = require_dealer_context()
	if isinstance(items, str):
		items = json.loads(items or "[]")
	if not items:
		frappe.throw(_("কমপক্ষে একটি প্রোডাক্ট বা বাইক যোগ করুন"))

	if (customer_id or "").strip():
		cust_id = _assert_dealer_customer_ownership(ctx, customer_id.strip())
	else:
		res_c = create_dealer_customer(
			customer_name=new_customer_name,
			mobile=new_customer_mobile,
			address=new_customer_address,
		)
		cust_id = res_c["name"]

	cust_doc = frappe.db.get_value("Customer", cust_id, ["customer_name", "mobile_no"], as_dict=True) or {}

	doc = frappe.get_doc(
		{
			"doctype": "Dealer Retail Sale",
			"dealer_point": ctx.dealer_point,
			"dealer_customer": ctx.dealer_customer,
			"warehouse": ctx.warehouse,
			"sale_date": sale_date or today(),
			"customer": cust_id,
			"customer_name": cust_doc.get("customer_name") or cust_id,
			"customer_mobile": cust_doc.get("mobile_no") or new_customer_mobile or "",
			"payment_mode": payment_mode or "Cash",
			"discount_amount": flt(discount_amount),
			"paid_amount": 0,
			"remarks": (remarks or "").strip(),
			"items": [],
		}
	)

	chassis_sales = []
	for row in items:
		code = (row.get("item_code") or "").strip()
		chassis_no = (row.get("chassis_no") or "").strip()
		qty = flt(row.get("qty") or 1)
		if chassis_no and not code:
			code = frappe.db.get_value("Serial No", chassis_no, "item_code") or ""
		if not code or qty <= 0:
			continue

		if chassis_no:
			if not frappe.db.exists("Serial No", chassis_no):
				frappe.throw(_("Chassis No পাওয়া যায়নি: {0}").format(chassis_no))
			sn_cust = frappe.db.get_value("Serial No", chassis_no, "customer")
			if ctx.dealer_customer and sn_cust != ctx.dealer_customer:
				frappe.throw(_("এই Chassis ({0}) আপনার ডিলার স্টকে নেই").format(chassis_no))
			qty = 1
			chassis_sales.append(chassis_no)

		rate = flt(row.get("rate")) or flt(frappe.db.get_value("Item", code, "standard_rate"))
		doc.append("items", {"item_code": code, "chassis_no": chassis_no or None, "qty": qty, "rate": rate})

	if not doc.items:
		frappe.throw(_("বিক্রির জন্য বৈধ আইটেম দিন"))

	doc.validate()
	if paid_amount is None or paid_amount == "":
		doc.paid_amount = doc.grand_total
	else:
		doc.paid_amount = flt(paid_amount)
	doc.insert(ignore_permissions=True)
	doc.post_stock_issue()

	# Transfer chassis & register end customer
	for ch in chassis_sales:
		frappe.db.set_value("Serial No", ch, "customer", cust_id, update_modified=False)
		if frappe.db.exists("DocType", "Dealer Customer Registration"):
			frappe.get_doc(
				{
					"doctype": "Dealer Customer Registration",
					"dealer": ctx.dealer_customer or ctx.dealer_point,
					"dealer_point": ctx.dealer_point,
					"end_customer": cust_id,
					"chassis_no": ch,
					"mobile": doc.customer_mobile,
					"registration_date": doc.sale_date,
				}
			).insert(ignore_permissions=True)

	return {
		"name": doc.name,
		"customer": cust_id,
		"customer_name": doc.customer_name,
		"grand_total": doc.grand_total,
		"due_amount": doc.due_amount,
		"stock_entry": doc.stock_entry,
	}


@frappe.whitelist()
def collect_retail_sale_due(sale_name: str, amount: float):
	"""Collect customer due strictly for a sale owned by this Dealer Point."""
	ctx = require_dealer_context()
	doc = frappe.get_doc("Dealer Retail Sale", sale_name)
	if doc.dealer_point != ctx.dealer_point:
		frappe.throw(_("অন্য ডিলারের হিসাব পরিবর্তন করার অনুমতি নেই"), frappe.PermissionError)
	add_amt = flt(amount)
	if add_amt <= 0:
		frappe.throw(_("বৈধ টাকার পরিমাণ দিন"))
	doc.paid_amount = flt(doc.paid_amount) + add_amt
	doc.save(ignore_permissions=True)
	return {"name": doc.name, "paid_amount": doc.paid_amount, "due_amount": doc.due_amount, "payment_status": doc.payment_status}


@frappe.whitelist()
def list_dealer_service_jobs(limit: int = 50):
	"""Return ONLY Workshop Job Cards serviced at this Dealer Point."""
	ctx = require_dealer_context()
	if not frappe.db.exists("DocType", "Workshop Job Card"):
		return []
	return frappe.get_all(
		"Workshop Job Card",
		filters={"dealer_point": ctx.dealer_point},
		fields=[
			"name",
			"posting_date",
			"chassis_no",
			"vehicle_model",
			"customer",
			"registered_owner",
			"is_resold_vehicle",
			"current_owner_name",
			"current_owner_mobile",
			"service_type",
			"status",
			"grand_total",
		],
		order_by="posting_date desc, creation desc",
		limit=cint_limit(limit),
	)


@frappe.whitelist()
def create_dealer_service_job(
	chassis_no: str = "",
	vehicle_item: str = "",
	current_mileage: int = 0,
	service_type: str = "Paid Service",
	is_resold_vehicle: int = 0,
	current_owner_name: str = "",
	current_owner_mobile: str = "",
	customer_id: str = "",
	labor_charge: float = 0,
	parts: str | list = "[]",
):
	"""Create a Workshop Job Card locked strictly to this Dealer Point."""
	ctx = require_dealer_context()
	if isinstance(parts, str):
		parts = json.loads(parts or "[]")

	if customer_id:
		_assert_dealer_customer_ownership(ctx, customer_id)

	services = []
	svc_item = "K7-SVC-LABOR" if frappe.db.exists("Item", "K7-SVC-LABOR") else frappe.db.get_value(
		"Item", {"is_stock_item": 0}, "name"
	)
	if svc_item:
		services.append(
			{
				"service_item": svc_item,
				"description": f"{service_type} at {ctx.point_name}",
				"labor_charge": 0 if service_type == "Free Service" else flt(labor_charge),
			}
		)

	job_data = {
		"doctype": "Workshop Job Card",
		"company": _company(ctx.dealer_customer, ctx.warehouse),
		"dealer_point": ctx.dealer_point,
		"chassis_no": (chassis_no or "").strip() or None,
		"vehicle_item": (vehicle_item or "").strip() or None,
		"posting_date": today(),
		"current_mileage": cint(current_mileage),
		"service_type": service_type,
		"status": "Open",
		"customer": (customer_id or "").strip() or None,
		"is_resold_vehicle": cint(is_resold_vehicle),
		"current_owner_name": (current_owner_name or "").strip() or None,
		"current_owner_mobile": (current_owner_mobile or "").strip() or None,
		"services": services,
		"parts": [
			{
				"item_code": p["item_code"],
				"qty": flt(p.get("qty") or 1),
				"rate": flt(p.get("rate")) or flt(frappe.db.get_value("Item", p["item_code"], "standard_rate")),
			}
			for p in parts
			if p.get("item_code")
		],
	}
	job = frappe.get_doc(job_data)
	job.insert(ignore_permissions=True)
	return {
		"name": job.name,
		"dealer_point": job.dealer_point,
		"grand_total": job.grand_total,
		"customer": job.customer,
		"current_owner_name": job.current_owner_name,
	}


@frappe.whitelist()
def list_orders(limit: int = 20):
	ctx = require_dealer_context()
	if not ctx.dealer_customer:
		return []
	orders = frappe.get_all(
		"Sales Order",
		filters={"customer": ctx.dealer_customer, "docstatus": ["<", 2]},
		fields=["name", "transaction_date", "status", "docstatus", "grand_total", "delivery_status", "per_delivered"],
		order_by="creation desc",
		limit=cint_limit(limit),
	)
	if not orders:
		return []
	names = [o["name"] for o in orders]
	items_by_parent: dict[str, list] = {}
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", names]},
		fields=["parent", "item_code", "item_name", "qty", "delivered_qty", "rate", "amount"],
		order_by="idx asc",
	):
		items_by_parent.setdefault(row["parent"], []).append(row)

	dn_by_so: dict[str, list[str]] = {}
	for dni in frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": ["in", names], "docstatus": 1},
		fields=["against_sales_order", "parent"],
	):
		dn_by_so.setdefault(dni["against_sales_order"], [])
		if dni["parent"] not in dn_by_so[dni["against_sales_order"]]:
			dn_by_so[dni["against_sales_order"]].append(dni["parent"])

	for o in orders:
		o["items"] = items_by_parent.get(o["name"], [])
		dns = dn_by_so.get(o["name"], [])
		o["delivery_notes"] = dns
		o["stock_received"] = any(
			frappe.db.exists(
				"Stock Entry",
				{"docstatus": 1, "remarks": ["like", f"%[DEALER_RECEIPT:Delivery Note:{dn}]%"]},
			)
			for dn in dns
		)
	return orders


@frappe.whitelist()
def list_invoices(limit: int = 30):
	ctx = require_dealer_context()
	if not ctx.dealer_customer:
		return []
	return frappe.get_all(
		"Sales Invoice",
		filters={"customer": ctx.dealer_customer, "docstatus": 1},
		fields=["name", "posting_date", "grand_total", "outstanding_amount", "status", "currency"],
		order_by="posting_date desc",
		limit=cint_limit(limit),
	)


@frappe.whitelist()
def catalog(item_group: str | None = None):
	"""Sellable items for dealer portal (Company Order / Local Purchase / POS)."""
	ctx = require_dealer_context()
	filters = {"disabled": 0, "is_stock_item": 1}
	if item_group:
		filters["item_group"] = item_group
	else:
		filters["item_group"] = ["!=", "Demo Item Group"]
	items = frappe.get_all(
		"Item",
		filters=filters,
		fields=["name", "item_name", "item_group", "standard_rate", "valuation_rate", "stock_uom", "has_serial_no", "oem_part_no"],
		order_by="item_group, item_name",
		limit=300,
	)
	wh_map = {}
	if ctx.warehouse:
		for b in frappe.get_all(
			"Bin", filters={"warehouse": ctx.warehouse}, fields=["item_code", "actual_qty"], limit=500
		):
			wh_map[b.item_code] = flt(b.actual_qty)
	for it in items:
		it["dealer_stock_qty"] = wh_map.get(it.name, 0.0)
	priority = {"Motorcycles": 0, "Spare Parts": 1, "Consumables": 2, "Helmets": 3}
	items.sort(key=lambda x: (priority.get(x.item_group, 9), x.item_name or ""))
	return items


@frappe.whitelist()
def place_order(items: str | list, delivery_date: str | None = None):
	"""Create Sales Order from Brand Company strictly for this Dealer."""
	ctx = require_dealer_context()
	customer = ctx.dealer_customer
	if not customer:
		frappe.throw(_("এই ডিলার পয়েন্টের সাথে কোম্পানি ডিলার অ্যাকাউন্ট লিংক করা নেই"))
	if isinstance(items, str):
		items = json.loads(items)
	if not items:
		frappe.throw(_("কমপক্ষে একটি আইটেম দিন"))

	company = _company(customer, ctx.warehouse)
	src_wh = (
		frappe.db.get_value("Warehouse", {"company": company, "warehouse_name": "Finished Goods", "is_group": 0}, "name")
		or frappe.db.get_value("Warehouse", {"company": company, "warehouse_name": "Stores", "is_group": 0}, "name")
		or frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name")
		or ctx.warehouse
	)
	so_payload = {
		"doctype": "Sales Order",
		"company": company,
		"customer": customer,
		"transaction_date": today(),
		"delivery_date": delivery_date or today(),
		"order_type": "Sales",
		"set_warehouse": src_wh,
		"selling_price_list": "Standard Selling"
		if frappe.db.exists("Price List", "Standard Selling")
		else None,
		"items": [],
	}
	if frappe.get_meta("Sales Order").has_field("dealer_point"):
		so_payload["dealer_point"] = ctx.dealer_point
	so = frappe.get_doc(so_payload)
	for row in items:
		code = row.get("item_code")
		qty = flt(row.get("qty") or 0)
		if not code or qty <= 0:
			continue
		rate = flt(row.get("rate")) or flt(frappe.db.get_value("Item", code, "standard_rate"))
		so.append(
			"items",
			{
				"item_code": code,
				"qty": qty,
				"rate": rate,
				"delivery_date": delivery_date or today(),
				"warehouse": src_wh,
			},
		)
	if not so.items:
		frappe.throw(_("বৈধ আইটেম নেই"))

	so.flags.ignore_permissions = True
	from motoxtra.dealer import run_as_admin_preserving_session

	with run_as_admin_preserving_session():
		so.insert(ignore_permissions=True)
	if ctx.user and ctx.user != "Administrator":
		so.db_set("owner", ctx.user, update_modified=False)
	return {"name": so.name, "grand_total": so.grand_total, "status": so.status, "docstatus": so.docstatus}


@frappe.whitelist()
def register_end_customer(customer_name: str, chassis_no: str, mobile: str | None = None):
	"""Dealer registers retail buyer against a chassis sold ONLY to this dealer."""
	ctx = require_dealer_context()
	dealer = ctx.dealer_customer or ctx.dealer_point
	customer_name = (customer_name or "").strip()
	chassis_no = (chassis_no or "").strip()
	if not customer_name or not chassis_no:
		frappe.throw(_("কাস্টমার নাম ও Chassis No লাগবে"))

	if not frappe.db.exists("Serial No", chassis_no):
		frappe.throw(_("Chassis / Serial পাওয়া যায়নি: {0}").format(chassis_no))

	sn = frappe.get_doc("Serial No", chassis_no)
	if sn.customer != ctx.dealer_customer:
		ctype = frappe.db.get_value("Customer", sn.customer, "customer_type") if sn.customer else None
		if ctype == "Individual":
			frappe.throw(_("এই Chassis ইতিমধ্যে এন্ড কাস্টমারের নামে আছে"))
		frappe.throw(_("এই গাড়ি আপনার ডিলার পয়েন্টের স্টকে নেই ({0})").format(sn.customer or "Unassigned"), frappe.PermissionError)

	res_c = create_dealer_customer(customer_name=customer_name, mobile=mobile or "")
	end_customer = res_c["name"]

	frappe.db.set_value("Serial No", chassis_no, "customer", end_customer, update_modified=False)

	if frappe.db.exists("DocType", "Dealer Customer Registration"):
		frappe.get_doc(
			{
				"doctype": "Dealer Customer Registration",
				"dealer": dealer,
				"dealer_point": ctx.dealer_point,
				"end_customer": end_customer,
				"chassis_no": chassis_no,
				"mobile": mobile,
				"registration_date": today(),
			}
		).insert(ignore_permissions=True)

	return {
		"end_customer": end_customer,
		"chassis_no": chassis_no,
		"message": _("নিবন্ধন সম্পন্ন"),
	}


@frappe.whitelist()
def search_chassis(q: str):
	"""Strictly return ONLY chassis assigned to the logged-in dealer point."""
	ctx = require_dealer_context()
	q = (q or "").strip()
	if len(q) < 2 or not ctx.dealer_customer:
		return []
	rows = frappe.get_all(
		"Serial No",
		filters={"name": ["like", f"%{q}%"], "customer": ctx.dealer_customer},
		fields=["name", "item_code", "customer", "status", "warehouse"],
		limit=15,
	)
	for r in rows:
		r["mine"] = 1
	return rows
