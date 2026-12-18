"""Auto-sync delivered stock from Company Delivery Note / Sales Invoice into Dealer Point Warehouse."""

from __future__ import annotations

import frappe
from frappe.utils import cint, flt, today

from motoxtra.dealer import get_dealer_context, run_as_admin_preserving_session


def _receipt_marker(doctype: str, name: str) -> str:
	return f"[DEALER_RECEIPT:{doctype}:{name}]"


def _resolve_dealer_point_for_delivery(doc) -> frappe._dict | None:
	if not frappe.db.exists("DocType", "Service Dealer Point"):
		return None

	# 1. Exact Sales Order -> dealer_point (handles multi-branch dealers sharing one Customer)
	so_names = list({r.get("against_sales_order") for r in (doc.get("items") or []) if r.get("against_sales_order")})
	for so_name in so_names:
		so_dp = None
		if frappe.get_meta("Sales Order").has_field("dealer_point"):
			so_dp = frappe.db.get_value("Sales Order", so_name, "dealer_point")
		if not so_dp:
			so_owner = frappe.db.get_value("Sales Order", so_name, "owner")
			if so_owner and so_owner != "Administrator":
				owner_ctx = get_dealer_context(so_owner)
				if owner_ctx and owner_ctx.dealer_customer == doc.customer:
					so_dp = owner_ctx.dealer_point
		if so_dp:
			dp = frappe.db.get_value(
				"Service Dealer Point",
				so_dp,
				["name", "point_name", "dealer_customer", "service_warehouse", "is_active"],
				as_dict=True,
			)
			if dp and cint(dp.is_active) and dp.service_warehouse:
				return dp

	# 2. Fallback: active Service Dealer Point mapped to this Customer
	if doc.get("customer"):
		dp = frappe.db.get_value(
			"Service Dealer Point",
			{"dealer_customer": doc.customer, "is_active": 1},
			["name", "point_name", "dealer_customer", "service_warehouse", "is_active"],
			as_dict=True,
		)
		if dp and dp.service_warehouse:
			return dp
	return None


def _extract_serials(row) -> list[str]:
	serials: list[str] = []
	if row.get("serial_no"):
		for part in str(row.serial_no).replace(",", "\n").splitlines():
			s = part.strip()
			if s:
				serials.append(s)
	if row.get("serial_and_batch_bundle") and frappe.db.exists("DocType", "Serial and Batch Entry"):
		rows = frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": row.serial_and_batch_bundle},
			fields=["serial_no"],
		)
		for r in rows:
			if r.serial_no and r.serial_no not in serials:
				serials.append(r.serial_no)
	return serials


def on_company_delivery_submit(doc, method=None):
	"""Receive delivered goods into the Dealer Point's isolated Store Warehouse."""
	if cint(doc.get("is_return")) == 1 or cint(doc.get("docstatus")) != 1:
		return
	if doc.doctype == "Sales Invoice" and cint(doc.get("update_stock")) != 1:
		return

	dp = _resolve_dealer_point_for_delivery(doc)
	if not dp or not dp.service_warehouse:
		return

	marker = _receipt_marker(doc.doctype, doc.name)
	already = frappe.db.get_value(
		"Stock Entry",
		{"docstatus": 1, "remarks": ["like", f"%{marker}%"]},
		"name",
	)
	if already:
		return

	receipt_items = []
	for row in doc.get("items") or []:
		qty = flt(row.get("qty"))
		if not row.get("item_code") or qty <= 0:
			continue
		item_info = frappe.db.get_value(
			"Item",
			row.item_code,
			["has_serial_no", "is_stock_item", "valuation_rate", "standard_rate"],
			as_dict=True,
		) or {}
		if not cint(item_info.get("is_stock_item", 1)):
			continue

		if cint(item_info.get("has_serial_no")):
			for sn in _extract_serials(row):
				if frappe.db.exists("Serial No", sn) and not frappe.db.get_value("Serial No", sn, "customer"):
					frappe.db.set_value("Serial No", sn, "customer", doc.customer, update_modified=False)
			continue

		rate = (
			flt(row.get("rate"))
			or flt(row.get("incoming_rate"))
			or flt(item_info.get("valuation_rate"))
			or flt(item_info.get("standard_rate"))
		)
		item_row = {
			"item_code": row.item_code,
			"qty": qty,
			"t_warehouse": dp.service_warehouse,
			"basic_rate": rate,
		}
		if rate <= 0:
			item_row["allow_zero_valuation_rate"] = 1
		receipt_items.append(item_row)

	if not receipt_items:
		return

	company = frappe.db.get_value("Warehouse", dp.service_warehouse, "company") or doc.company
	se = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": company,
			"posting_date": doc.get("posting_date") or today(),
			"to_warehouse": dp.service_warehouse,
			"remarks": f"Dealer Stock Receipt from Company {doc.doctype} {doc.name} ({dp.name}) {marker}",
			"items": receipt_items,
		}
	)
	with run_as_admin_preserving_session():
		se.flags.ignore_permissions = True
		se.insert(ignore_permissions=True)
		se.submit()


def on_company_delivery_cancel(doc, method=None):
	"""Reverse the auto-created Dealer Point Stock Entry if Company cancels its delivery."""
	marker = _receipt_marker(doc.doctype, doc.name)
	names = frappe.get_all(
		"Stock Entry",
		filters={"docstatus": 1, "remarks": ["like", f"%{marker}%"]},
		pluck="name",
	)
	if not names:
		return
	with run_as_admin_preserving_session():
		for name in names:
			se = frappe.get_doc("Stock Entry", name)
			se.flags.ignore_permissions = True
			se.cancel()


def backfill_existing_deliveries():
	"""Sync any already-submitted Delivery Notes / update-stock Sales Invoices for Dealer Points."""
	dealer_customers = list(
		{
			c
			for c in frappe.get_all(
				"Service Dealer Point", filters={"is_active": 1}, pluck="dealer_customer"
			)
			if c
		}
	)
	if not dealer_customers:
		return []
	created = []
	for dn_name in frappe.get_all(
		"Delivery Note",
		filters={"customer": ["in", dealer_customers], "docstatus": 1, "is_return": 0},
		pluck="name",
	):
		dn = frappe.get_doc("Delivery Note", dn_name)
		on_company_delivery_submit(dn)
		created.append(dn_name)
	for si_name in frappe.get_all(
		"Sales Invoice",
		filters={"customer": ["in", dealer_customers], "docstatus": 1, "is_return": 0, "update_stock": 1},
		pluck="name",
	):
		si = frappe.get_doc("Sales Invoice", si_name)
		on_company_delivery_submit(si)
		created.append(si_name)
	frappe.db.commit()
	return created
