"""Data for the CA Pay Stub print format."""

import frappe
from frappe.contacts.doctype.address.address import get_company_address
from frappe.utils import flt

from canada_compliance.payroll import history
from canada_compliance.payroll.engine import ZERO, D

EARNING_LABELS = [
	("Regular", "Straight time"),
	("Salary", "Salary"),
	("Overtime", "Overtime"),
	("Vacation Pay", "VacPay-Paid Out"),
	("Holiday Pay", "Stat-pay"),
]
DEDUCTION_LABELS = [
	(("CPP",), "CPP", "CPP - Employee"),
	(("CPP2",), "CPP2", "CPP2 - Employee"),
	(("EI",), "EI", "EI - Employee"),
	(("Federal Tax", "Provincial Tax"), "Income Tax", "Income Tax"),
]
EMPLOYER_LABELS = [
	("Employer CPP", "CPP - Company"),
	("Employer CPP2", "CPP2 - Company"),
	("Employer EI", "EI - Company"),
]


def get_pay_stub(name):
	"""Rows with current and year-to-date amounts. Needs read access to the slip."""
	slip = frappe.get_doc("Salary Slip", name)
	slip.check_permission("read")
	types = history.component_types()
	before = history.get_totals(slip)

	def current(table, kinds):
		return sum((D(r.amount) for r in slip.get(table) if types.get(r.salary_component) in kinds), ZERO)

	def line(label, now, ytd):
		return frappe._dict(label=label, current=flt(now), ytd=flt(ytd))

	def untagged(table):
		now = {}
		for r in slip.get(table):
			if not types.get(r.salary_component):
				now[r.salary_component] = now.get(r.salary_component, ZERO) + D(r.amount)
		names = list(dict.fromkeys([*now, *before.other[table]]))
		return [
			line(n, now.get(n, ZERO), before.other[table].get(n, ZERO) + now.get(n, ZERO))
			for n in names
			if now.get(n) or before.other[table].get(n)
		]

	earnings = []
	for kind, label in EARNING_LABELS:
		now = current("earnings", (kind,))
		ytd = before.year[kind] + now
		if now or ytd:
			earnings.append(line(label, now, ytd))
	earnings += untagged("earnings")

	deductions = []
	for kinds, key, label in DEDUCTION_LABELS:
		now = current("deductions", kinds)
		ytd = before.year[key] + now
		if now or ytd or key != "CPP2":
			deductions.append(line(label, now, ytd))
	deductions += untagged("deductions")

	employer = [
		frappe._dict(label=label, current=flt(current("employer_contributions", (kind,))))
		for kind, label in EMPLOYER_LABELS
		if current("employer_contributions", (kind,)) or kind != "Employer CPP2"
	]

	vacation_paid = current("earnings", ("Vacation Pay",))
	accrued_now = sum(
		(D(r.amount) for r in slip.accrued_benefits if types.get(r.salary_component) == "Vacation Pay"), ZERO
	)
	vacation_component = next(
		(r.salary_component for r in slip.earnings if types.get(r.salary_component) == "Vacation Pay"), None
	)
	payout = bool(
		vacation_component
		and frappe.get_cached_value("Salary Component", vacation_component, "accrual_component")
	)
	earned_now = accrued_now if accrued_now or payout else vacation_paid
	taxable = sum((D(r.amount) for r in slip.earnings if history.is_taxable_earning(r)), ZERO)
	ytd_earnings = sum(D(r.ytd) for r in earnings)
	ytd_deductions = sum(D(r.ytd) for r in deductions)

	address = get_company_address(slip.company)
	employee = frappe.db.get_value(
		"Employee", slip.employee, ["current_address", "permanent_address"], as_dict=True
	)
	return frappe._dict(
		earnings=earnings,
		deductions=deductions,
		employer=employer,
		hours=flt(slip.total_working_hours) if slip.salary_slip_based_on_timesheet else 0,
		hour_rate=flt(slip.hour_rate),
		gross=flt(slip.gross_pay),
		gross_ytd=flt(ytd_earnings),
		total_deduction=flt(slip.total_deduction),
		total_deduction_ytd=flt(ytd_deductions),
		net=flt(slip.net_pay),
		net_ytd=flt(ytd_earnings - ytd_deductions),
		taxable=flt(taxable),
		taxable_ytd=flt(before.taxable + taxable),
		vacation_earned=flt(earned_now),
		vacation_earned_ytd=flt(before.year["Vacation Earned"] + earned_now),
		vacation_paid=flt(vacation_paid),
		vacation_paid_ytd=flt(before.year["Vacation Pay"] + vacation_paid),
		vacation_balance=flt(before.vacation_balance + earned_now - vacation_paid),
		employee_address=(employee.current_address or employee.permanent_address or "") if employee else "",
		company=frappe.db.get_value(
			"Company", slip.company, ["company_name", "company_logo", "registration_details", "website"], as_dict=True
		),
		company_address=address.get("company_address_display") if address else "",
	)
