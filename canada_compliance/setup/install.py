import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from canada_compliance.setup.rates import RATES

COMPONENT_TYPES = [
	"Regular", "Salary", "Overtime", "Holiday Pay", "Vacation Pay",
	"Federal Tax", "Provincial Tax", "CPP", "CPP2", "EI",
	"Employer CPP", "Employer CPP2", "Employer EI",
]


def _employee_field(fieldname, label, fieldtype, insert_after, **extra):
	return dict(fieldname=fieldname, label=label, fieldtype=fieldtype, insert_after=insert_after, **extra)


CUSTOM_FIELDS = {
	"Employee": [
		_employee_field("ca_payroll_section", "Canada Payroll", "Section Break", "ctc", collapsible=1),
		_employee_field("ca_province", "Province of Employment", "Select", "ca_payroll_section", options="\nOntario"),
		_employee_field(
			"ca_vacation_rate", "Contract Vacation Rate %", "Percent", "ca_province",
			description="Leave 0 for the statutory minimum",
		),
		_employee_field("ca_cpp_exempt", "CPP Exempt", "Check", "ca_vacation_rate"),
		_employee_field("ca_ei_exempt", "EI Exempt", "Check", "ca_cpp_exempt"),
		_employee_field("ca_payroll_column", "", "Column Break", "ca_ei_exempt"),
		_employee_field(
			"ca_td1_federal", "TD1 Federal Claim", "Float", "ca_payroll_column",
			description="Leave 0 for the basic personal amount",
		),
		_employee_field(
			"ca_td1_provincial", "TD1 Provincial Claim", "Float", "ca_td1_federal",
			description="Leave 0 for the basic personal amount",
		),
		_employee_field("ca_additional_tax", "Additional Tax per Pay", "Float", "ca_td1_provincial"),
	],
	"Salary Component": [
		dict(
			fieldname="ca_type", label="Canada Statutory Type", fieldtype="Select",
			insert_after="type", options="\n".join(["", *COMPONENT_TYPES]),
		)
	],
}


def after_install():
	make_custom_fields()
	seed_rates()


def make_custom_fields():
	create_custom_fields(CUSTOM_FIELDS, update=True)


def seed_rates():
	"""Create missing rate records. Existing records are never changed."""
	for data in RATES:
		name = f"{data['jurisdiction']}-{data['effective_from']}"
		if not frappe.db.exists("Canada Payroll Rate", name):
			frappe.get_doc({"doctype": "Canada Payroll Rate", **data}).insert(ignore_permissions=True)


def before_uninstall():
	for doctype, fields in CUSTOM_FIELDS.items():
		for field in fields:
			name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": field["fieldname"]})
			if name:
				frappe.delete_doc("Custom Field", name, ignore_permissions=True)
