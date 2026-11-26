"""Canadian payroll on top of the standard Salary Slip.

Registered through the ``extend_doctype_class`` hook. Stock HRMS builds the rows
from the salary structure; this fills in the amounts of rows whose Salary
Component has a Canada statutory type. Slips of companies outside Canada, and
Canadian structures without CPP, EI or tax components, are left untouched.

A row that comes from Additional Salary is treated as a manual entry and is never
overwritten.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate

from canada_compliance.payroll import history
from canada_compliance.payroll.engine import (
	ZERO,
	D,
	EmployeeProfile,
	YearToDate,
	compute_deductions,
	money,
	public_holiday_pay,
	vacation_rate,
	work_week_start,
)

PERIODS = {"Weekly": 52, "Fortnightly": 26, "Bimonthly": 24, "Monthly": 12}
STATUTORY = {"CPP", "EI", "Federal Tax", "Provincial Tax"}
DEDUCTION_RESULT = {
	"CPP": "cpp",
	"CPP2": "cpp2",
	"EI": "ei",
	"Federal Tax": "federal_tax",
	"Provincial Tax": "provincial_tax",
}
EMPLOYER_RESULT = {
	"Employer CPP": "employer_cpp",
	"Employer CPP2": "employer_cpp2",
	"Employer EI": "employer_ei",
}


class CanadaSalarySlip:
	def calculate_component_amounts(self, component_type):
		super().calculate_component_amounts(component_type)
		types = self._ca_types()
		if not types:
			return
		if component_type == "earnings":
			self._ca_earnings(types)
		elif component_type == "deductions":
			self._ca_deductions(types)
		else:
			self._ca_employer(types)

	def _ca_types(self):
		"""Component types, or None when this slip is not a Canadian statutory slip."""
		if frappe.get_cached_value("Company", self.company, "country") != "Canada":
			return None
		types = history.component_types()
		structure = self._evaluated_components.get("deductions") or []
		if not any(types.get(r.salary_component) in STATUTORY for r in structure):
			return None
		return types

	def _ca_rows(self, table, types, kind):
		return [r for r in self.get(table) if types.get(r.salary_component) == kind]

	def _ca_set(self, table, types, kind, amount):
		rows = self._ca_rows(table, types, kind)
		if any(r.additional_salary for r in rows):
			return
		if not rows:
			if amount:
				frappe.throw(
					_("Salary Structure {0} needs a component of Canada type {1}").format(
						self.salary_structure, frappe.bold(kind)
					)
				)
			return
		rows[0].amount = rows[0].default_amount = float(amount)

	def _ca_sum(self, table, types, kinds):
		return sum((D(r.amount) for r in self.get(table) if types.get(r.salary_component) in kinds), ZERO)

	def _ca_employee(self):
		employee = frappe.get_cached_doc("Employee", self.employee)
		if employee.ca_province != "Ontario":
			frappe.throw(
				_("Set Province of Employment on Employee {0}. Only Ontario is supported.").format(self.employee)
			)
		if not employee.date_of_birth:
			frappe.throw(_("Date of birth is required for CPP on Employee {0}").format(self.employee))
		return employee

	# ---------- earnings ----------
	def _ca_earnings(self, types):
		employee = self._ca_employee()
		pay_date = getdate(self.posting_date)
		rate = vacation_rate(employee.ca_vacation_rate, employee.date_of_joining, pay_date)
		structure = self._evaluated_components.get("earnings") or []
		vacation_row = next(
			(r for r in structure if types.get(r.salary_component) == "Vacation Pay"), None
		)
		accrued = bool(vacation_row and vacation_row.accrual_component)
		self.flags.ca_vacation_accrued = accrued

		salaried = self._ca_sum("earnings", types, ("Salary",)) > 0
		holiday_rows = self._ca_rows("earnings", types, "Holiday Pay")
		if holiday_rows and not any(r.additional_salary for r in holiday_rows):
			# salaried staff already receive the holiday in their salary
			amount = ZERO if salaried else self._ca_holiday_pay(rate)
			self._ca_set("earnings", types, "Holiday Pay", amount)

		if not vacation_row:
			return
		eligible = self._ca_sum("earnings", types, ("Regular", "Salary", "Overtime", "Holiday Pay"))
		amount = money(eligible * rate / 100)
		if not accrued:
			self._ca_set("earnings", types, "Vacation Pay", amount)
			return
		for row in self.accrued_benefits:
			if row.salary_component == vacation_row.salary_component:
				row.amount = float(amount)
		for entry in self.benefit_ledger_components:
			if entry.get("salary_component") == vacation_row.salary_component and entry.get("is_accrual"):
				entry["amount"] = float(amount)

	def _ca_holiday_pay(self, rate):
		from hrms.utils.holiday_list import get_holiday_list_for_employee

		start, end = getdate(self.start_date), getdate(self.end_date)
		holiday_list = get_holiday_list_for_employee(self.employee, raise_exception=False, as_on=start)
		if not holiday_list:
			return ZERO
		holidays = frappe.get_all(
			"Holiday",
			filters={"parent": holiday_list, "weekly_off": 0, "holiday_date": ["between", [start, end]]},
			pluck="holiday_date",
			order_by="holiday_date asc",
		)
		total = ZERO
		for holiday in map(getdate, holidays):
			week = work_week_start(start, holiday)
			weeks = [week - timedelta(weeks=n) for n in (4, 3, 2, 1)]
			weekly = history.weekly_earnings(self, weeks, rate)
			try:
				total += public_holiday_pay(holiday, start, weekly)
			except KeyError as missing:
				frappe.throw(
					_(
						"Public holiday {0}: earnings for the work week starting {1} are unknown. Add it to the"
						" Weekly History of the Canada Opening Balance, or enter holiday pay as Additional Salary."
					).format(frappe.format(holiday, "Date"), frappe.format(missing.args[0], "Date"))
				)
		return total

	# ---------- deductions ----------
	def _ca_deductions(self, types):
		employee = self._ca_employee()
		pay_date = getdate(self.posting_date)
		periods = PERIODS.get(self.payroll_frequency)
		if not periods:
			frappe.throw(_("Canadian payroll does not support the {0} frequency").format(self.payroll_frequency))

		totals = history.get_totals(self)
		taxable = sum((D(r.amount) for r in self.earnings if history.is_taxable_earning(r)), ZERO)
		pretax = sum(
			(
				D(r.amount)
				for r in self.deductions
				if r.exempted_from_income_tax and not types.get(r.salary_component)
			),
			ZERO,
		)
		result = compute_deductions(
			earnings=taxable,
			pretax_deductions=pretax,
			pay_date=pay_date,
			periods=periods,
			employee=EmployeeProfile(
				date_of_birth=getdate(employee.date_of_birth),
				td1_federal=D(employee.ca_td1_federal),
				td1_provincial=D(employee.ca_td1_provincial),
				additional_tax=D(employee.ca_additional_tax),
				cpp_exempt=bool(employee.ca_cpp_exempt),
				ei_exempt=bool(employee.ca_ei_exempt),
			),
			ytd=YearToDate(
				pensionable=totals.taxable,
				cpp=totals.year["CPP"],
				cpp2=totals.year["CPP2"],
				ei=totals.year["EI"],
			),
			federal=get_rates("Federal", pay_date),
			provincial=get_rates(employee.ca_province, pay_date),
		)
		self.flags.ca_result = result
		for kind, attribute in DEDUCTION_RESULT.items():
			self._ca_set("deductions", types, kind, getattr(result, attribute))
		self._ca_warn_drafts()

	def _ca_employer(self, types):
		result = self.flags.ca_result
		if not result:
			return
		# match the employee amounts actually on the slip, including manual ones
		cpp = self._ca_sum("deductions", types, ("CPP",))
		cpp2 = self._ca_sum("deductions", types, ("CPP2",))
		ei = self._ca_sum("deductions", types, ("EI",))
		multiplier = D(get_rates("Federal", getdate(self.posting_date))["ei_employer_multiplier"])
		amounts = {"employer_cpp": cpp, "employer_cpp2": cpp2, "employer_ei": money(ei * multiplier)}
		for kind, attribute in EMPLOYER_RESULT.items():
			self._ca_set("employer_contributions", types, kind, amounts[attribute])

	def _ca_warn_drafts(self):
		year = getdate(self.posting_date).year
		drafts = frappe.get_all(
			"Salary Slip",
			filters={
				"employee": self.employee,
				"company": self.company,
				"docstatus": 0,
				"name": ["!=", self.name or ""],
				"posting_date": ["between", [f"{year}-01-01", frappe.utils.add_days(self.posting_date, -1)]],
			},
			pluck="name",
		)
		if drafts:
			frappe.msgprint(
				_("Year-to-date amounts ignore these unsubmitted earlier slips: {0}").format(", ".join(drafts)),
				alert=True,
			)


def get_rates(jurisdiction, pay_date):
	"""Rate record in force on the payment date. A new calendar year needs its own record."""
	pay_date = getdate(pay_date)
	name = frappe.db.get_value(
		"Canada Payroll Rate",
		{
			"jurisdiction": jurisdiction,
			"effective_from": ["between", [f"{pay_date.year}-01-01", pay_date]],
		},
		order_by="effective_from desc",
	)
	if not name:
		frappe.throw(
			_("No Canada Payroll Rate for {0} covering payment date {1}").format(
				jurisdiction, frappe.format(pay_date, "Date")
			)
		)
	return frappe.get_cached_doc("Canada Payroll Rate", name).as_dict()
