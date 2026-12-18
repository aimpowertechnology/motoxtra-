frappe.query_reports["Dealer Point Consolidated Summary"] = {
	filters: [
		{
			fieldname: "dealer_point",
			label: __("Dealer Point"),
			fieldtype: "Link",
			options: "Service Dealer Point",
		}
	]
};
