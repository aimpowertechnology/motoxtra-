app_name = "motoxtra"
app_title = "MotoXtra"
app_publisher = "Aim Power Technology"
app_description = "Motorcycle dealer portal and assembly helpers"
app_email = "aimpowertechnology@gmail.com"
app_license = "mit"

# Apps
# ------------------

required_apps = ["erpnext", "carxtra"]

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "motoxtra",
		"logo": "/assets/erpnext/images/erpnext-logo.svg",
		"title": "MotoXtra Dealer Portal",
		"route": "/dealer",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/motoxtra/css/motoxtra.css"
# app_include_js = "/assets/motoxtra/js/motoxtra.js"

# include js, css files in header of web template
# web_include_css = "/assets/motoxtra/css/motoxtra.css"
# web_include_js = "/assets/motoxtra/js/motoxtra.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "motoxtra/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "motoxtra/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
role_home_page = {
	"Dealer": "dealer"
}

website_route_rules = [
	{"from_route": "/dealer", "to_route": "dealer"},
]

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "motoxtra.utils.jinja_methods",
# 	"filters": "motoxtra.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "motoxtra.install.before_install"
# after_install = "motoxtra.install.after_install"
after_migrate = "motoxtra.setup_fields.setup_dealer_fields"

# Uninstallation
# ------------

# before_uninstall = "motoxtra.uninstall.before_uninstall"
# after_uninstall = "motoxtra.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "motoxtra.utils.before_app_install"
# after_app_install = "motoxtra.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "motoxtra.utils.before_app_uninstall"
# after_app_uninstall = "motoxtra.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "motoxtra.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "motoxtra.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["motoxtra.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Delivery Note": {
		"on_submit": "motoxtra.stock_sync.on_company_delivery_submit",
		"on_cancel": "motoxtra.stock_sync.on_company_delivery_cancel",
	},
	"Sales Invoice": {
		"on_submit": "motoxtra.stock_sync.on_company_delivery_submit",
		"on_cancel": "motoxtra.stock_sync.on_company_delivery_cancel",
	},
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"motoxtra.tasks.all"
# 	],
# 	"daily": [
# 		"motoxtra.tasks.daily"
# 	],
# 	"hourly": [
# 		"motoxtra.tasks.hourly"
# 	],
# 	"weekly": [
# 		"motoxtra.tasks.weekly"
# 	],
# 	"monthly": [
# 		"motoxtra.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "motoxtra.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "motoxtra.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "motoxtra.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "motoxtra.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["motoxtra.utils.before_request"]
# after_request = ["motoxtra.utils.after_request"]

# Job Events
# ----------
# before_job = ["motoxtra.utils.before_job"]
# after_job = ["motoxtra.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"motoxtra.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

