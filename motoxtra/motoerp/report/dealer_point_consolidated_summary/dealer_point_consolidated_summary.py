from __future__ import annotations

import frappe
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"label": "Dealer Point", "fieldname": "dealer_point", "fieldtype": "Link", "options": "Service Dealer Point", "width": 230},
		{"label": "City", "fieldname": "city_district", "fieldtype": "Data", "width": 110},
		{"label": "Customers", "fieldname": "customers_count", "fieldtype": "Int", "width": 90},
		{"label": "Retail Sales", "fieldname": "retail_sales", "fieldtype": "Currency", "width": 125},
		{"label": "Customer Due", "fieldname": "customer_due", "fieldtype": "Currency", "width": 120},
		{"label": "Local Purchase", "fieldname": "local_purchase", "fieldtype": "Currency", "width": 125},
		{"label": "Supplier Due", "fieldname": "supplier_due", "fieldtype": "Currency", "width": 120},
		{"label": "Parts Stock Value", "fieldname": "parts_stock_value", "fieldtype": "Currency", "width": 135},
		{"label": "Bikes in Stock", "fieldname": "bikes_stock", "fieldtype": "Int", "width": 100},
		{"label": "Service Jobs", "fieldname": "service_jobs", "fieldtype": "Int", "width": 95},
		{"label": "Company Due", "fieldname": "company_due", "fieldtype": "Currency", "width": 125},
	]

	dp_filters = {"is_active": 1}
	if filters.get("dealer_point"):
		dp_filters["name"] = filters.dealer_point

	points = frappe.get_all(
		"Service Dealer Point",
		filters=dp_filters,
		fields=["name", "city_district", "dealer_customer", "service_warehouse"],
		order_by="point_name asc",
	)

	rows = []
	for p in points:
		dp = p.name
		cust_cnt = frappe.db.count("Customer", {"created_by_dealer_point": dp})

		rs = frappe.db.sql(
			"SELECT ifnull(sum(grand_total),0) as total, ifnull(sum(due_amount),0) as due FROM `tabDealer Retail Sale` WHERE dealer_point=%s",
			dp,
			as_dict=True,
		)[0]

		lp = frappe.db.sql(
			"SELECT ifnull(sum(grand_total),0) as total, ifnull(sum(due_amount),0) as due FROM `tabDealer Local Purchase` WHERE dealer_point=%s",
			dp,
			as_dict=True,
		)[0]

		parts_val = 0.0
		if p.service_warehouse:
			parts_val = flt(
				frappe.db.sql(
					"""
					SELECT ifnull(sum(b.stock_value), 0)
					FROM `tabBin` b JOIN `tabItem` i ON i.name = b.item_code
					WHERE b.warehouse = %s AND ifnull(i.has_serial_no, 0) = 0
					""",
					p.service_warehouse,
				)[0][0]
			)

		bikes_cnt = frappe.db.count("Serial No", {"customer": p.dealer_customer}) if p.dealer_customer else 0
		srv_cnt = frappe.db.count("Workshop Job Card", {"dealer_point": dp}) if frappe.db.exists("DocType", "Workshop Job Card") else 0

		comp_due = 0.0
		if p.dealer_customer:
			comp_due = flt(
				frappe.db.sql(
					"SELECT ifnull(sum(outstanding_amount),0) FROM `tabSales Invoice` WHERE customer=%s AND docstatus=1",
					p.dealer_customer,
				)[0][0]
			)

		rows.append(
			{
				"dealer_point": dp,
				"city_district": p.city_district or "",
				"customers_count": cust_cnt,
				"retail_sales": flt(rs.total),
				"customer_due": flt(rs.due),
				"local_purchase": flt(lp.total),
				"supplier_due": flt(lp.due),
				"parts_stock_value": parts_val,
				"bikes_stock": bikes_cnt,
				"service_jobs": srv_cnt,
				"company_due": comp_due,
			}
		)

	return columns, rows
