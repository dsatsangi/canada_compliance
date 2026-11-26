"""One-call setup of salary components, accounts and holidays for a Canadian company.

    bench --site <site> execute canada_compliance.setup.company.setup_company --kwargs "{'company': '...'}"

Safe to run again: only missing records are created.
"""

import frappe
from frappe import _

CPP_EE = "Canada Pension Plan – Employee Contribution"
CPP_ER = "Canada Pension Plan – Employer Contribution"
EI_EE = "Employment Insurance – Employee Contribution"
EI_ER = "Employment Insurance – Employer Contribution"
INCOME_TAX = "Federal Income Tax Deduction"

# component, abbreviation, type, Canada type, account, liability account
COMPONENTS = [
	("CA Regular Pay", "CA_REG", "Earning", "Regular", "Basic Salary", None),
	("CA Salary", "CA_SAL", "Earning", "Salary", "Basic Salary", None),
	("CA Overtime Pay", "CA_OT", "Earning", "Overtime", "Basic Salary", None),
	("CA Public Holiday Pay", "CA_STAT", "Earning", "Holiday Pay", "Statutory Pay", None),
	("CA Vacation Pay", "CA_VAC", "Earning", "Vacation Pay", "Vacation Pay", None),
	("CA Other Earnings", "CA_OTH", "Earning", "", "Basic Salary", None),
	("CA Federal Income Tax", "CA_FIT", "Deduction", "Federal Tax", INCOME_TAX, None),
	("CA Ontario Income Tax", "CA_PIT", "Deduction", "Provincial Tax", INCOME_TAX, None),
	("CA CPP Employee", "CA_CPP", "Deduction", "CPP", CPP_EE, None),
	("CA CPP2 Employee", "CA_CPP2", "Deduction", "CPP2", CPP_EE, None),
	("CA EI Employee", "CA_EI", "Deduction", "EI", EI_EE, None),
	("CA CPP Employer", "CA_ERCPP", "Employer Contribution", "Employer CPP", "Employer CPP Expense", CPP_ER),
	("CA CPP2 Employer", "CA_ERCPP2", "Employer Contribution", "Employer CPP2", "Employer CPP Expense", CPP_ER),
	("CA EI Employer", "CA_EREI", "Employer Contribution", "Employer EI", "Employer EI Expense", EI_ER),
]
LIABILITIES = {CPP_EE, CPP_ER, EI_EE, EI_ER, INCOME_TAX}

ONTARIO_HOLIDAYS = {
	2026: ["01-01", "02-16", "04-03", "05-18", "07-01", "09-07", "10-12", "12-25", "12-26"],
	2027: ["01-01", "02-15", "03-26", "05-24", "07-01", "09-06", "10-11", "12-25", "12-26"],
}
HOLIDAY_NAMES = [
	"New Year's Day", "Family Day", "Good Friday", "Victoria Day", "Canada Day",
	"Labour Day", "Thanksgiving Day", "Christmas Day", "Boxing Day",
]


def setup_company(company):
	if frappe.get_cached_value("Company", company, "country") != "Canada":
		frappe.throw(_("{0} is not a Canadian company").format(company))
	for name, abbr, kind, ca_type, account, liability in COMPONENTS:
		_component(company, name, abbr, kind, ca_type, account, liability)
	return {"components": len(COMPONENTS), "holiday_list": _holiday_list()}


def _component(company, name, abbr, kind, ca_type, account, liability):
	if frappe.db.exists("Salary Component", name):
		doc = frappe.get_doc("Salary Component", name)
	else:
		doc = frappe.new_doc("Salary Component")
		doc.update(
			{
				"salary_component": name,
				"salary_component_abbr": abbr,
				"type": kind,
				"ca_type": ca_type,
				"depends_on_payment_days": 0,
				"is_tax_applicable": 1 if kind == "Earning" else 0,
				"remove_if_zero_valued": 0,
				"round_to_the_nearest_integer": 0,
			}
		)
		# amounts are filled by the app; the formula only makes the row appear
		if ca_type not in ("Regular", "Salary", "Overtime", ""):
			doc.update({"amount_based_on_formula": 1, "formula": "0"})
		elif ca_type == "Salary":
			doc.update({"amount_based_on_formula": 1, "formula": "base / 26"})
	if not any(row.company == company for row in doc.accounts):
		row = {"company": company, "account": _account(company, account)}
		if liability:
			row["liability_account"] = _account(company, liability)
		doc.append("accounts", row)
	doc.save(ignore_permissions=True)


def _account(company, account_name):
	existing = frappe.db.get_value("Account", {"company": company, "account_name": account_name})
	if existing:
		return existing
	if account_name in LIABILITIES:
		root_type, parents = "Liability", ("Payroll Tax Payable", "Duties and Taxes", "Current Liabilities")
	else:
		root_type, parents = "Expense", ("Salary", "Indirect Expenses")
	parent = None
	for candidate in parents:
		parent = frappe.db.get_value(
			"Account", {"company": company, "account_name": candidate, "is_group": 1}
		)
		if parent:
			break
	if not parent:
		parent = frappe.db.get_value(
			"Account", {"company": company, "root_type": root_type, "is_group": 1}, order_by="lft desc"
		)
	return (
		frappe.get_doc(
			{"doctype": "Account", "company": company, "account_name": account_name, "parent_account": parent}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _holiday_list():
	name = "Ontario Public Holidays 2026-2027"
	if not frappe.db.exists("Holiday List", name):
		holidays = [
			{"holiday_date": f"{year}-{day}", "description": label, "weekly_off": 0}
			for year, days in ONTARIO_HOLIDAYS.items()
			for day, label in zip(days, HOLIDAY_NAMES, strict=True)
		]
		frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": name,
				"from_date": "2026-01-01",
				"to_date": "2027-12-31",
				"holidays": holidays,
			}
		).insert(ignore_permissions=True)
	return name
