"""Earnings history of an employee: submitted salary slips plus the opening balance
entered for pay made before the ERP took over.

Years are calendar years of the PAYMENT date (``posting_date``), as CRA counts them.
"""

from collections import defaultdict

import frappe
from frappe.utils import add_days, getdate

from canada_compliance.payroll.engine import ZERO, D

EARNING_TYPES = ("Regular", "Salary", "Overtime", "Holiday Pay", "Vacation Pay")


def component_types():
	"""{salary component: statutory type} for components tagged for Canada."""
	rows = frappe.get_all(
		"Salary Component", filters={"ca_type": ["is", "set"]}, fields=["name", "ca_type"]
	)
	return {r.name: r.ca_type for r in rows}


def is_taxable_earning(row):
	return bool(
		row.get("is_tax_applicable")
		and not row.get("do_not_include_in_total")
		and not row.get("statistical_component")
	)


def get_opening_balance(employee, company, pay_date):
	"""Opening balance of the payment year, if this payment comes after it."""
	name = frappe.db.get_value(
		"Canada Opening Balance",
		{"employee": employee, "company": company, "year": getdate(pay_date).year},
	)
	if not name:
		return None
	opening = frappe.get_doc("Canada Opening Balance", name)
	return opening if getdate(pay_date) > getdate(opening.as_of_pay_date) else None


def get_prior_slips(slip):
	"""Submitted slips of this employee paid before this one (all years)."""
	rows = frappe.get_all(
		"Salary Slip",
		filters={
			"employee": slip.employee,
			"company": slip.company,
			"docstatus": 1,
			"name": ["!=", slip.name or ""],
			"posting_date": ["<=", slip.posting_date],
		},
		fields=["name", "posting_date", "start_date", "end_date", "hour_rate"],
		order_by="posting_date asc",
	)
	return [
		r
		for r in rows
		if getdate(r.posting_date) < getdate(slip.posting_date)
		or getdate(r.start_date) < getdate(slip.start_date)
	]


def get_totals(slip):
	"""Totals BEFORE this slip.

	Returns a dict with:
	  year       {statutory type: amount} for the payment year
	  other      {component: amount} of untagged earnings and deductions, payment year
	  taxable    taxable (= pensionable = insurable) earnings, payment year
	  vacation_balance  vacation pay earned but not paid, all years
	"""
	pay_date = getdate(slip.posting_date)
	types = component_types()
	year = defaultdict(lambda: ZERO)
	other = {"earnings": defaultdict(lambda: ZERO), "deductions": defaultdict(lambda: ZERO)}
	taxable = ZERO
	vacation_balance = ZERO

	opening = get_opening_balance(slip.employee, slip.company, pay_date)
	if opening:
		taxable = D(opening.earnings)
		year["CPP"] = D(opening.cpp)
		year["CPP2"] = D(opening.cpp2)
		year["EI"] = D(opening.ei)
		year["Income Tax"] = D(opening.income_tax)
		year["Vacation Earned"] = D(opening.vacation_earned)
		year["Vacation Pay"] = D(opening.vacation_paid)
		year["Holiday Pay"] = D(opening.holiday_pay)
		year["Regular"] = taxable - year["Holiday Pay"] - year["Vacation Pay"]
		vacation_balance = year["Vacation Earned"] - year["Vacation Pay"]

	slips = get_prior_slips(slip)
	if opening:
		slips = [s for s in slips if getdate(s.posting_date) > getdate(opening.as_of_pay_date)]
	if not slips:
		return frappe._dict(year=year, other=other, taxable=taxable, vacation_balance=vacation_balance)

	by_name = {s.name: getdate(s.posting_date) for s in slips}
	details = frappe.get_all(
		"Salary Detail",
		filters={"parenttype": "Salary Slip", "parent": ["in", list(by_name)]},
		fields=[
			"parent", "parentfield", "salary_component", "amount",
			"is_tax_applicable", "do_not_include_in_total", "statistical_component",
		],
	)
	accruals = frappe.get_all(
		"Employee Benefit Detail",
		filters={"parenttype": "Salary Slip", "parentfield": "accrued_benefits", "parent": ["in", list(by_name)]},
		fields=["parent", "salary_component", "amount"],
	)

	for row in accruals:
		if types.get(row.salary_component) == "Vacation Pay":
			vacation_balance += D(row.amount)
			if by_name[row.parent].year == pay_date.year:
				year["Vacation Earned"] += D(row.amount)

	accrued = {(r.parent, r.salary_component) for r in accruals}
	for row in details:
		kind = types.get(row.salary_component)
		amount = D(row.amount)
		# vacation paid in cash each pay is earned and paid at once; a payout of an
		# accrued component only reduces the balance
		paid_as_earned = (
			kind == "Vacation Pay"
			and row.parentfield == "earnings"
			and (row.parent, row.salary_component) not in accrued
			and not frappe.get_cached_value("Salary Component", row.salary_component, "accrual_component")
		)
		if kind == "Vacation Pay" and not paid_as_earned:
			vacation_balance -= amount
		if by_name[row.parent].year != pay_date.year:
			continue
		if row.parentfield == "earnings" and is_taxable_earning(row):
			taxable += amount
		if kind in ("Federal Tax", "Provincial Tax"):
			year["Income Tax"] += amount
		if kind:
			year[kind] += amount
			if paid_as_earned:
				year["Vacation Earned"] += amount
		elif row.parentfield in other:
			other[row.parentfield][row.salary_component] += amount

	return frappe._dict(year=year, other=other, taxable=taxable, vacation_balance=vacation_balance)


def weekly_earnings(slip, week_starts, vacation_rate):
	"""{week start: (regular wages, vacation pay)} for the requested work weeks.

	A week is known when every day of it is covered by the opening balance history,
	a submitted slip, this slip, or falls before the employee joined. Wages come
	from timesheet logs. Unknown weeks are left out.
	"""
	joined = frappe.get_cached_value("Employee", slip.employee, "date_of_joining")
	daily = defaultdict(lambda: [ZERO, ZERO])
	covered = set()

	def cover(start, end):
		day = getdate(start)
		while day <= getdate(end):
			covered.add(day)
			day = getdate(add_days(day, 1))

	opening_name = frappe.get_all(
		"Canada Opening Balance",
		filters={"employee": slip.employee, "company": slip.company},
		pluck="name",
	)
	for name in opening_name:
		for row in frappe.get_doc("Canada Opening Balance", name).weekly_history:
			start = getdate(row.week_start)
			cover(start, add_days(start, 6))
			daily[start][0] += D(row.regular_wages)
			daily[start][1] += D(row.vacation_pay)

	history_days = set(covered)
	periods = [
		(s.start_date, s.end_date, s.hour_rate, _timesheets(s.name), _paid_vacation(s.name))
		for s in get_prior_slips(slip)
	]
	periods.append(
		(slip.start_date, slip.end_date, slip.hour_rate, [t.time_sheet for t in slip.timesheets], None)
	)
	accrued = slip.flags.ca_vacation_accrued

	for start, end, hour_rate, timesheets, vacation_paid in periods:
		cover(start, end)
		if not timesheets:
			continue
		if vacation_paid is None:
			vacation_paid = not accrued
		logs = frappe.get_all(
			"Timesheet Detail",
			filters={"parent": ["in", timesheets]},
			fields=["from_time", "hours"],
		)
		for log in logs:
			day = getdate(log.from_time)
			# weeks typed on the opening balance win over slips for the same days
			if day in history_days or not getdate(start) <= day <= getdate(end):
				continue
			wages = D(log.hours) * D(hour_rate)
			daily[day][0] += wages
			if vacation_paid:
				daily[day][1] += wages * D(vacation_rate) / 100

	weekly = {}
	for week in week_starts:
		days = [getdate(add_days(week, n)) for n in range(7)]
		if all(d in covered or (joined and d < getdate(joined)) for d in days):
			weekly[week] = (
				sum((daily[d][0] for d in days if d in daily), ZERO),
				sum((daily[d][1] for d in days if d in daily), ZERO),
			)
	return weekly


def _timesheets(slip_name):
	return frappe.get_all("Salary Slip Timesheet", filters={"parent": slip_name}, pluck="time_sheet")


def _paid_vacation(slip_name):
	types = component_types()
	rows = frappe.get_all(
		"Salary Detail",
		filters={"parent": slip_name, "parenttype": "Salary Slip", "parentfield": "earnings", "amount": [">", 0]},
		pluck="salary_component",
	)
	return any(types.get(c) == "Vacation Pay" for c in rows)
