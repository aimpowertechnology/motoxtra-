"""Dealer portal helpers — resolve logged-in user to isolated Service Dealer Point + Customer + Warehouse."""

from __future__ import annotations

from contextlib import contextmanager

import frappe
from frappe import _


@contextmanager
def run_as_admin_preserving_session():
	"""Run internal ERPNext insert/submit as Administrator without wiping HTTP session.sid or session.data."""
	prev_user = frappe.session.user
	if prev_user == "Administrator":
		yield
		return
	prev_user_perms = getattr(frappe.local, "user_perms", None)
	frappe.local.session.user = "Administrator"
	frappe.local.user_perms = None
	try:
		yield
	finally:
		frappe.local.session.user = prev_user
		frappe.local.user_perms = prev_user_perms


def _build_point_context(dp_name: str) -> frappe._dict:
	dp = frappe.db.get_value(
		"Service Dealer Point",
		dp_name,
		["name", "point_name", "point_type", "dealer_customer", "service_warehouse", "city_district", "phone", "address"],
		as_dict=True,
	)
	if not dp:
		return frappe._dict()
	dealer_cust = dp.dealer_customer
	dealer_name = (
		frappe.db.get_value("Customer", dealer_cust, "customer_name")
		if dealer_cust
		else dp.point_name
	)
	return frappe._dict(
		{
			"dealer_point": dp.name,
			"point_name": dp.point_name,
			"point_type": dp.point_type,
			"dealer_customer": dealer_cust,
			"dealer_name": dealer_name or dp.point_name,
			"warehouse": dp.service_warehouse,
			"city_district": dp.city_district or "",
			"phone": dp.phone or "",
			"address": dp.address or "",
		}
	)


def get_dealer_context(user: str | None = None) -> frappe._dict | None:
	user = user or frappe.session.user
	if not user or user == "Guest":
		return None

	if user == "Administrator":
		req_dp = frappe.form_dict.get("dealer_point")
		if req_dp and frappe.db.exists("Service Dealer Point", req_dp):
			return _build_point_context(req_dp)
		req_cust = frappe.form_dict.get("dealer")
		if req_cust:
			dp = frappe.db.get_value("Service Dealer Point", {"dealer_customer": req_cust, "is_active": 1}, "name")
			if dp:
				return _build_point_context(dp)
		default_dp = (
			frappe.db.get_value("Service Dealer Point", {"dealer_customer": "Padma Motors", "is_active": 1}, "name")
			or frappe.db.get_value("Service Dealer Point", {"point_type": "3S Authorized Dealer", "is_active": 1}, "name")
			or frappe.db.get_value("Service Dealer Point", {"is_active": 1}, "name")
		)
		if default_dp:
			return _build_point_context(default_dp)

	# 1) Direct Portal User assignment on Service Dealer Point (multi-branch / multi-point exact match)
	if frappe.db.exists("DocType", "Service Dealer Point"):
		dp_row = frappe.db.sql(
			"""
			SELECT sdp.name
			FROM `tabPortal User` pu
			JOIN `tabService Dealer Point` sdp ON sdp.name = pu.parent
			WHERE pu.parenttype = 'Service Dealer Point'
				AND pu.user = %s
				AND ifnull(sdp.is_active, 0) = 1
			LIMIT 1
			""",
			(user,),
			as_dict=True,
		)
		if dp_row:
			return _build_point_context(dp_row[0].name)

	# 2) Fallback: Portal User or Contact linked to a Dealer Customer -> active Service Dealer Point
	cust = frappe.db.get_value("Portal User", {"parenttype": "Customer", "user": user}, "parent")
	if not cust:
		contact = frappe.db.get_value("Contact", {"email_id": user}, "name") or frappe.db.get_value(
			"Contact Email", {"email_id": user}, "parent"
		)
		if contact:
			cust = frappe.db.get_value(
				"Dynamic Link",
				{"parenttype": "Contact", "parent": contact, "link_doctype": "Customer"},
				"link_name",
			)
	if cust:
		dp = frappe.db.get_value("Service Dealer Point", {"dealer_customer": cust, "is_active": 1}, "name")
		if dp:
			return _build_point_context(dp)
		return frappe._dict(
			{
				"dealer_point": cust,
				"point_name": cust,
				"point_type": "3S Authorized Dealer",
				"dealer_customer": cust,
				"dealer_name": frappe.db.get_value("Customer", cust, "customer_name") or cust,
				"warehouse": None,
				"city_district": "",
				"phone": "",
				"address": "",
			}
		)

	return None


def require_dealer_context() -> frappe._dict:
	if frappe.session.user == "Guest":
		frappe.throw(_("লগইন করুন"), frappe.PermissionError)
	ctx = get_dealer_context()
	if not ctx or not ctx.dealer_point:
		frappe.throw(_("এই ইউজার কোনো ডিলার পয়েন্টের সাথে লিংক নেই"), frappe.PermissionError)
	return ctx


def get_dealer_customer(user: str | None = None) -> str | None:
	ctx = get_dealer_context(user)
	return (ctx.dealer_customer or ctx.dealer_point) if ctx else None


def require_dealer() -> str:
	ctx = require_dealer_context()
	return ctx.dealer_customer or ctx.dealer_point


def ensure_dealer_role():
	if not frappe.db.exists("Role", "Dealer"):
		frappe.get_doc(
			{
				"doctype": "Role",
				"role_name": "Dealer",
				"desk_access": 0,
				"is_custom": 1,
			}
		).insert(ignore_permissions=True)


def set_portal_context(context, title: str, active_tab: str = "home"):
	context.no_cache = 1
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/dealer"
		raise frappe.Redirect

	ctx = get_dealer_context()
	if not ctx and frappe.session.user != "Administrator":
		frappe.throw(_("ডিলার পয়েন্ট অ্যাকাউন্ট লিংক নেই। অ্যাডমিনের সাথে যোগাযোগ করুন।"), frappe.PermissionError)

	context.ctx = ctx or frappe._dict()
	context.dealer_point = context.ctx.get("dealer_point") or ""
	context.point_name = context.ctx.get("point_name") or ""
	context.city_district = context.ctx.get("city_district") or ""
	context.warehouse = context.ctx.get("warehouse") or ""
	context.customer = context.ctx.get("dealer_customer") or ""
	context.customer_name = context.ctx.get("dealer_name") or ""
	context.active_tab = active_tab
	context.title = _(title)
	context.show_sidebar = False
	context.is_admin = frappe.session.user == "Administrator"
	context.all_dealer_points = (
		frappe.get_all(
			"Service Dealer Point",
			filters={"is_active": 1},
			fields=["name", "point_name", "city_district"],
			order_by="point_name asc",
		)
		if context.is_admin and frappe.db.exists("DocType", "Service Dealer Point")
		else []
	)
	context.moto_dp_json = frappe.as_json(
		{"dealer_point": context.dealer_point, "is_admin": context.is_admin}
	)
