import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, nowdate

from canada_compliance.payroll.pay_calendar import create_due_payroll_entries, process_calendar
# imported as a module so its test class is not collected a second time
from canada_compliance.tests import test_salary_slip as slips
from canada_compliance.tests.test_salary_slip import COMPANY, HOURLY, SALARIED, insert, make_masters

# the second period is shortened on purpose: pay dates do not follow a fixed 14-day step
PERIODS = [
	("2026-03-15", "2026-03-28", "2026-03-30", "2026-04-02"),
	("2026-03-29", "2026-04-11", "2026-04-14", "2026-04-17"),
]


class TestCanadaPayCalendar(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_masters()

	def setUp(self):
		frappe.db.savepoint("ca_calendar_test")
		company = frappe.get_cached_doc("Company", COMPANY)
		self.cost_center = company.cost_center
		self.payable = company.default_payroll_payable_account or frappe.db.get_value(
			"Account",
			{"company": COMPANY, "account_name": ["like", "%Payroll Payable%"], "is_group": 0},
		)
		frappe.db.set_value("Account", self.payable, "account_type", "Payable")
		self.helper = slips.TestCanadaSalarySlip("test_matches_cra_calculator")

	def tearDown(self):
		frappe.db.rollback(save_point="ca_calendar_test")

	def employee(self, structure=HOURLY):
		employee = self.helper.employee(structure, base=52000 if structure == SALARIED else 0)
		frappe.db.set_value(
			"Salary Structure Assignment", {"employee": employee}, "payroll_payable_account", self.payable
		)
		return employee

	def calendar(self, periods=PERIODS, **values):
		data = dict(
			doctype="Canada Pay Calendar", company=COMPANY, year=2026, payroll_frequency="Fortnightly",
			enabled=1, payroll_payable_account=self.payable, cost_center=self.cost_center,
			periods=[dict(start_date=s, end_date=e, run_date=r, pay_date=p) for s, e, r, p in periods],
		)
		data.update(values)
		return insert(data)

	def entries(self):
		return frappe.get_all(
			"Payroll Entry",
			filters={"company": COMPANY},
			fields=["name", "docstatus", "start_date", "end_date", "posting_date", "salary_slip_based_on_timesheet"],
			order_by="start_date, salary_slip_based_on_timesheet",
		)

	def test_draft_entry_on_the_pay_run_date(self):
		employee = self.employee()
		calendar = self.calendar()
		create_due_payroll_entries("2026-03-30")
		(entry,) = self.entries()
		self.assertEqual(
			(entry.docstatus, entry.start_date, entry.end_date, entry.posting_date),
			(0, getdate("2026-03-15"), getdate("2026-03-28"), getdate("2026-04-02")),
		)
		self.assertEqual(entry.salary_slip_based_on_timesheet, 1)
		doc = frappe.get_doc("Payroll Entry", entry.name)
		self.assertEqual([r.employee for r in doc.employees], [employee])
		calendar.reload()
		self.assertEqual(calendar.periods[0].created_on, getdate("2026-03-30"))
		self.assertFalse(calendar.periods[1].created_on)
		self.assertEqual(frappe.db.count("Salary Slip", {"company": COMPANY}), 0)

	def test_created_entry_can_be_submitted(self):
		employee = self.employee()
		self.helper.fortnight(employee, "2026-03-16")
		self.calendar(periods=[("2026-03-15", "2026-03-28", "2026-03-30", "2026-04-02")])
		create_due_payroll_entries("2026-03-30")
		(entry,) = self.entries()
		frappe.get_doc("Payroll Entry", entry.name).submit()
		slip = frappe.get_doc("Salary Slip", {"payroll_entry": entry.name})
		self.assertEqual((slip.docstatus, slip.gross_pay), (0, 2080))

	def test_hourly_and_salaried_get_separate_entries(self):
		self.employee(HOURLY)
		self.employee(SALARIED)
		self.calendar()
		create_due_payroll_entries("2026-03-30")
		self.assertEqual([e.salary_slip_based_on_timesheet for e in self.entries()], [0, 1])

	def test_only_between_run_date_and_pay_date(self):
		self.employee()
		self.calendar()
		for day in ("2026-03-29", "2026-04-03", "2026-04-13"):
			create_due_payroll_entries(day)
		self.assertEqual(self.entries(), [])
		# a missed run is caught up until the pay date
		create_due_payroll_entries("2026-04-17")
		self.assertEqual([e.start_date for e in self.entries()], [getdate("2026-03-29")])

	def test_runs_once_and_manual_run_recreates(self):
		self.employee()
		calendar = self.calendar()
		create_due_payroll_entries("2026-03-30")
		create_due_payroll_entries("2026-03-31")
		(entry,) = self.entries()
		frappe.delete_doc("Payroll Entry", entry.name)
		create_due_payroll_entries("2026-04-01")
		self.assertEqual(self.entries(), [])
		calendar.reload()
		self.assertEqual(len(process_calendar(calendar, "2026-04-01", manual=True)), 1)
		self.assertEqual(process_calendar(calendar, "2026-04-01", manual=True), [])

	def test_entry_made_by_hand_is_not_duplicated(self):
		self.employee()
		calendar = self.calendar()
		process_calendar(calendar, "2026-03-30", manual=True)
		frappe.db.set_value("Canada Pay Period", calendar.periods[0].name, "created_on", None)
		create_due_payroll_entries("2026-03-31")
		self.assertEqual(len(self.entries()), 1)

	def test_nobody_eligible_is_retried(self):
		calendar = self.calendar()
		create_due_payroll_entries("2026-03-30")
		calendar.reload()
		self.assertFalse(calendar.periods[0].created_on)
		self.employee()
		create_due_payroll_entries("2026-03-31")
		self.assertEqual(len(self.entries()), 1)

	def test_pay_already_in_the_opening_balance_is_not_drafted(self):
		paid, due = self.employee(), self.employee()
		self.helper.opening(paid, as_of_pay_date="2026-04-02")
		self.helper.opening(due, as_of_pay_date="2026-03-20")
		self.calendar()
		create_due_payroll_entries("2026-03-30")
		(entry,) = self.entries()
		doc = frappe.get_doc("Payroll Entry", entry.name)
		self.assertEqual([r.employee for r in doc.employees], [due])

	def test_disabled_calendar(self):
		self.employee()
		self.calendar(enabled=0)
		create_due_payroll_entries("2026-03-30")
		self.assertEqual(self.entries(), [])

	def test_button_uses_today(self):
		self.employee()
		today = nowdate()
		year = getdate(add_days(today, 2)).year
		calendar = self.calendar(
			periods=[(add_days(today, -16), add_days(today, -3), today, add_days(today, 2))], year=year
		)
		self.assertEqual(len(calendar.create_due_entries()), 1)

	def test_period_validation(self):
		overlap = [PERIODS[0], ("2026-03-28", "2026-04-11", "2026-04-14", "2026-04-17")]
		self.assertRaisesRegex(frappe.ValidationError, "overlaps", self.calendar, periods=overlap)
		late_run = [("2026-03-15", "2026-03-28", "2026-04-03", "2026-04-02")]
		self.assertRaisesRegex(frappe.ValidationError, "Pay Run Date", self.calendar, periods=late_run)
		wrong_year = [("2025-12-07", "2025-12-20", "2025-12-22", "2025-12-26")]
		self.assertRaisesRegex(frappe.ValidationError, "not in 2026", self.calendar, periods=wrong_year)
