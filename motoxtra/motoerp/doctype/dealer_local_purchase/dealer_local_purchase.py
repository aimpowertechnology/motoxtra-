from __future__ import annotations

import frappe
from frappe.model.document import Document
from frappe.utils import flt, today


class DealerLocalPurchase(Document):
	def validate(self):
		total = 0.0
		for row in self.get("items") or []:
			row.amount = round(flt(row.qty) * flt(row.rate), 2)
			total += row.amount
		self.grand_total = round(total, 2)
		self.paid_amount = round(min(max(flt(self.paid_amount), 0.0), self.grand_total), 2)
		self.due_amount = round(max(0.0, self.grand_total - self.paid_amount), 2)
		if self.due_amount <= 0.01 and self.grand_total > 0:
			self.payment_status = "Paid"
		elif self.paid_amount > 0:
			self.payment_status = "Partly Paid"
		else:
			self.payment_status = "Unpaid"

	def post_to_stock(self):
		if self.stock_entry or not (self.get("items") or []) or not self.warehouse:
			return
		company = (
			frappe.db.get_value("Warehouse", self.warehouse, "company")
			or frappe.db.get_value("Company", {}, "name")
		)
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": company,
				"posting_date": self.purchase_date or today(),
				"to_warehouse": self.warehouse,
				"remarks": f"Dealer Local Purchase {self.name} ({self.dealer_point}) | Supplier: {self.local_supplier_name}",
				"items": [
					{
						"item_code": r.item_code,
						"qty": flt(r.qty),
						"t_warehouse": self.warehouse,
						"basic_rate": flt(r.rate),
					}
					for r in self.items
					if flt(r.qty) > 0
				],
			}
		)
		if se.items:
			from motoxtra.dealer import run_as_admin_preserving_session

			with run_as_admin_preserving_session():
				se.flags.ignore_permissions = True
				se.insert(ignore_permissions=True)
				se.submit()
			self.db_set("stock_entry", se.name, update_modified=False)
