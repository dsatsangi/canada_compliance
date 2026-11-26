# Copyright (c) 2026, Finclusive Tech and contributors
# For license information, please see license.txt
"""CRA remittance figures (PD7A layout) from submitted salary slips, by payment date."""

import frappe
from frappe import _

from canada_compliance.payroll.history import component_types

COLUMNS = [
	("employees", "Employees Paid", "Int", ()),
	("gross", "Gross Payroll", "Currency", ()),
	("tax", "Tax Deductions", "Currency", ("Federal Tax", "Provincial Tax")),
	("cpp_employee", "CPP - Employee", "Currency", ("CPP",)),
	("cpp_employer", "CPP - Company", "Currency", ("Employer CPP",)),
	("cpp2_employee", "CPP2 - Employee", "Currency", ("CPP2",)),
	("cpp2_employer", "CPP2 - Company", "Currency", ("Employer CPP2",)),
	("ei_employee", "EI - Employee", "Currency", ("EI",)),
	("ei_employer", "EI - Company", "Currency", ("Employer EI",)),
	("remittance", "Remittance", "Currency", ()),
]


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		dict(fieldname=f, label=_(label), fieldtype=kind, width=140, **({"options": "currency"} if kind == "Currency" else {}))
		for f, label, kind, _types in COLUMNS
	]
	slips = frappe.get_all(
		"Salary Slip",
		filters={
			"company": filters.company,
			"docstatus": 1,
			"posting_date": ["between", [filters.from_date, filters.to_date]],
		},
		fields=["name", "employee", "gross_pay"],
	)
	types = component_types()
	totals = {}
	if slips:
		for row in frappe.get_all(
			"Salary Detail",
			filters={"parenttype": "Salary Slip", "parent": ["in", [s.name for s in slips]]},
			fields=["salary_component", "amount"],
		):
			kind = types.get(row.salary_component)
			totals[kind] = totals.get(kind, 0) + row.amount

	data = {
		"employees": len({s.employee for s in slips}),
		"gross": round(sum(s.gross_pay for s in slips), 2),
		"currency": frappe.get_cached_value("Company", filters.company, "default_currency"),
	}
	remittance = 0
	for fieldname, _label, _kind, kinds in COLUMNS:
		if kinds:
			data[fieldname] = round(sum(totals.get(k, 0) for k in kinds), 2)
			remittance += data[fieldname]
	data["remittance"] = round(remittance, 2)
	return columns, [data]
