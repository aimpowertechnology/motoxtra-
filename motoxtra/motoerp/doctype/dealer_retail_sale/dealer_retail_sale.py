from __future__ import annotations

import frappe
from frappe.model.document import Document
from frappe.utils import cint, flt, today


class DealerRetailSale(Document):
	def validate(self):
		subtotal = 0.0
		for row in self.get("items") or []:
			row.amount = round(flt(row.qty) * flt(row.rate), 2)
			subtotal += row.amount
		self.subtotal = round(subtotal, 2)
		self.discount_amount = round(max(0.0, flt(self.discount_amount)), 2)
		self.grand_total = round(max(0.0, self.subtotal - self.discount_amount), 2)
		self.paid_amount = round(min(max(flt(self.paid_amount), 0.0), self.grand_total), 2)
		self.due_amount = round(max(0.0, self.grand_total - self.paid_amount), 2)
		if self.due_amount <= 0.01 and self.grand_total > 0:
			self.payment_status = "Paid"
		elif self.paid_amount > 0:
			self.payment_status = "Partly Paid"
		else:
			self.payment_status = "Unpaid"

	def post_stock_issue(self):
		if self.stock_entry or not self.warehouse:
			return
		company = (
			frappe.db.get_value("Warehouse", self.warehouse, "company")
			or frappe.db.get_value("Company", {}, "name")
		)
		non_serial_items = []
		for r in self.get("items") or []:
			has_serial = cint(frappe.db.get_value("Item", r.item_code, "has_serial_no"))
			if has_serial:
				continue
			avail = flt(
				frappe.db.get_value(
					"Bin", {"item_code": r.item_code, "warehouse": self.warehouse}, "actual_qty"
				)
			)
			if avail >= flt(r.qty) and flt(r.qty) > 0:
				non_serial_items.append({"item_code": r.item_code, "qty": flt(r.qty), "s_warehouse": self.warehouse})

		if non_serial_items:
			se = frappe.get_doc(
				{
					"doctype": "Stock Entry",
					"stock_entry_type": "Material Issue",
					"company": company,
					"posting_date": self.sale_date or today(),
					"from_warehouse": self.warehouse,
					"remarks": f"Dealer Retail Sale {self.name} ({self.dealer_point}) → {self.customer_name}",
					"items": non_serial_items,
				}
			)
			from motoxtra.dealer import run_as_admin_preserving_session

			with run_as_admin_preserving_session():
				se.flags.ignore_permissions = True
				se.insert(ignore_permissions=True)
				se.submit()
			self.db_set("stock_entry", se.name, update_modified=False)
