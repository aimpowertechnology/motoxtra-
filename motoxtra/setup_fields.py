"""Ensure custom dealer-isolation fields, Desk Sidebars, App Icons, and DCR dealer_point links exist."""

from __future__ import annotations

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def setup_dealer_fields():
	custom_fields = {
		"Customer": [
			{
				"fieldname": "dealer_ownership_section",
				"fieldtype": "Section Break",
				"label": "Dealer Point Ownership (Portal Isolation)",
				"insert_after": "represents_company",
				"collapsible": 1,
			},
			{
				"fieldname": "created_by_dealer_point",
				"fieldtype": "Link",
				"label": "Created By Dealer Point",
				"options": "Service Dealer Point",
				"insert_after": "dealer_ownership_section",
			},
			{
				"fieldname": "created_by_dealer",
				"fieldtype": "Link",
				"label": "Created By Dealer (Company)",
				"options": "Customer",
				"insert_after": "created_by_dealer_point",
			},
		],
		"Sales Order": [
			{
				"fieldname": "dealer_point",
				"fieldtype": "Link",
				"label": "Dealer Point",
				"options": "Service Dealer Point",
				"insert_after": "customer",
				"read_only": 1,
			},
		],
	}
	create_custom_fields(custom_fields, update=True)
	setup_motoxtra_workspace_and_backfill()


def setup_motoxtra_workspace_and_backfill():
	if frappe.db.exists("DocType", "Workspace Sidebar"):
		sb_name = frappe.db.get_value("Workspace Sidebar", {"module": "MotoERP"}, "name") or frappe.db.get_value(
			"Workspace Sidebar", {"title": "MotoERP"}, "name"
		)
		if sb_name:
			sb = frappe.get_doc("Workspace Sidebar", sb_name)
		else:
			sb = frappe.new_doc("Workspace Sidebar")
			sb.title = "MotoERP"
			sb.module = "MotoERP"
			sb.header_icon = "store"

		sb.items = []
		sb.append(
			"items",
			{
				"label": "Open Dealer Portal (/dealer)",
				"link_type": "URL",
				"url": "/dealer",
				"type": "Link",
				"icon": "globe",
			},
		)
		for dt in (
			"Service Dealer Point",
			"Dealer Retail Sale",
			"Dealer Local Purchase",
			"Dealer Customer Registration",
			"Workshop Job Card",
			"Model Parts Catalog",
		):
			if frappe.db.exists("DocType", dt):
				sb.append("items", {"label": dt, "link_type": "DocType", "link_to": dt, "type": "Link"})
		if frappe.db.exists("Report", "Dealer Point Consolidated Summary"):
			sb.append(
				"items",
				{
					"label": "Dealer Point Consolidated Summary",
					"link_type": "Report",
					"link_to": "Dealer Point Consolidated Summary",
					"type": "Link",
				},
			)
		sb.save(ignore_permissions=True)

	if frappe.db.exists("DocType", "Desktop Icon"):
		for label, icon_type, link_type, link_to, ext_link in (
			("MotoERP", "App", "Workspace Sidebar", "MotoERP", None),
			("Dealer Portal", "Link", "External", None, "/dealer"),
		):
			di_name = frappe.db.get_value("Desktop Icon", {"label": label}, "name")
			di = frappe.get_doc("Desktop Icon", di_name) if di_name else frappe.new_doc("Desktop Icon")
			di.label = label
			di.app = "motoxtra"
			di.icon_type = icon_type
			di.link_type = link_type
			di.link_to = link_to
			if ext_link:
				di.link = ext_link
			di.logo_url = "/assets/erpnext/images/erpnext-logo.svg"
			di.save(ignore_permissions=True)

	# Backfill blank dealer_point on Dealer Customer Registration rows
	if frappe.db.exists("DocType", "Dealer Customer Registration") and frappe.db.exists(
		"DocType", "Service Dealer Point"
	):
		for dcr in frappe.get_all(
			"Dealer Customer Registration",
			filters={"dealer_point": ["is", "not set"]},
			fields=["name", "dealer"],
		):
			if dcr.dealer:
				dp = frappe.db.get_value(
					"Service Dealer Point", {"dealer_customer": dcr.dealer, "is_active": 1}, "name"
				)
				if dp:
					frappe.db.set_value("Dealer Customer Registration", dcr.name, "dealer_point", dp, update_modified=False)

	frappe.db.commit()
