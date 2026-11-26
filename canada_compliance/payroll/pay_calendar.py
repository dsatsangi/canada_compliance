"""Draft Payroll Entries from a ``Canada Pay Calendar``.

A period is due from its pay run date up to its pay date, so a missed scheduler
run is caught up and old periods are never back-filled. Nothing is submitted.
"""

import frappe
from frappe.utils import getdate, nowdate
from hrms.payroll.doctype.payroll_entry.payroll_entry import get_employee_list


def create_due_payroll_entries(today=None):
	"""Daily scheduled job."""
	for name in frappe.get_all("Canada Pay Calendar", filters={"enabled": 1}, pluck="name"):
		process_calendar(frappe.get_doc("Canada Pay Calendar", name), today)


def process_calendar(calendar, today=None, manual=False):
	"""Create the missing draft entries of every due period and return their names.

	The scheduled job handles a period once: a draft that someone deletes or cancels
	is not brought back. A manual run creates it again.
	"""
	today = getdate(today or nowdate())
	created = []
	for period in calendar.periods:
		if not getdate(period.run_date) <= today <= getdate(period.pay_date):
			continue
		if period.created_on and not manual:
			continue

		handled = failed = False
		# hourly (timesheet) and salaried staff need separate Payroll Entries
		for timesheet_based in (1, 0):
			if has_payroll_entry(calendar, period, timesheet_based):
				handled = True
				continue
			frappe.db.savepoint("ca_pay_calendar")
			try:
				name = make_payroll_entry(calendar, period, timesheet_based)
			except Exception:
				if manual:
					raise
				frappe.db.rollback(save_point="ca_pay_calendar")
				frappe.log_error(
					title=f"Pay calendar {calendar.name}: payroll entry for {period.start_date} failed",
					reference_doctype=calendar.doctype,
					reference_name=calendar.name,
				)
				failed = True
				continue
			if name:
				created.append(name)
				handled = True

		if handled and not failed:
			period.db_set("created_on", today)
	return created


def paid_outside_erp(company, pay_date):
	"""Employees whose opening balance already includes a payment on or after this pay date."""
	return set(
		frappe.get_all(
			"Canada Opening Balance",
			filters={"company": company, "year": getdate(pay_date).year, "as_of_pay_date": [">=", pay_date]},
			pluck="employee",
		)
	)


def has_payroll_entry(calendar, period, timesheet_based):
	return frappe.db.exists(
		"Payroll Entry",
		{
			"company": calendar.company,
			"payroll_frequency": calendar.payroll_frequency,
			"start_date": period.start_date,
			"end_date": period.end_date,
			"salary_slip_based_on_timesheet": timesheet_based,
			"docstatus": ["<", 2],
		},
	)


def make_payroll_entry(calendar, period, timesheet_based):
	"""Draft Payroll Entry with its employees, or None when nobody is eligible."""
	currency = frappe.get_cached_value("Company", calendar.company, "default_currency")
	entry = frappe.new_doc("Payroll Entry")
	entry.update(
		{
			"company": calendar.company,
			"posting_date": period.pay_date,
			"start_date": period.start_date,
			"end_date": period.end_date,
			"payroll_frequency": calendar.payroll_frequency,
			"salary_slip_based_on_timesheet": timesheet_based,
			"currency": currency,
			"exchange_rate": 1,
			"payroll_payable_account": calendar.payroll_payable_account,
			"cost_center": calendar.cost_center,
		}
	)
	employees = get_employee_list(filters=entry.make_filters(), as_dict=True, ignore_match_conditions=True)
	paid = paid_outside_erp(calendar.company, period.pay_date)
	employees = [e for e in employees or [] if e.employee not in paid]
	if not employees:
		return None
	entry.set("employees", employees)
	entry.insert()
	return entry.name
