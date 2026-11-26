"""End-to-end tests through stock HRMS documents. Every test uses a new employee."""

from datetime import timedelta

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from canada_compliance.payroll.pay_stub import get_pay_stub
from canada_compliance.setup.company import setup_company

COMPANY = "CA Test Company"
HOURLY = "CA Test Hourly"
ACCRUED = "CA Test Hourly Accrued"
SALARIED = "CA Test Salaried"
ACCRUAL_COMPONENT = "CA Vacation Accrual"


def insert(doc, submit=False):
	doc = frappe.get_doc(doc).insert(ignore_permissions=True)
	if submit:
		doc.submit()
	return doc


def make_masters():
	if not frappe.db.exists("Company", COMPANY):
		insert(
			dict(doctype="Company", company_name=COMPANY, abbr="CATC", default_currency="CAD", country="Canada")
		)
	holiday_list = setup_company(COMPANY)["holiday_list"]
	if not frappe.db.exists("Holiday List Assignment", {"assigned_to": COMPANY, "docstatus": 1}):
		insert(
			dict(
				doctype="Holiday List Assignment", applicable_for="Company", assigned_to=COMPANY,
				holiday_list=holiday_list, from_date="2026-01-01",
			),
			submit=True,
		)
	for year in (2026, 2027):
		if not frappe.db.exists("Payroll Period", f"CA Test {year}"):
			insert(
				{
					"doctype": "Payroll Period", "__newname": f"CA Test {year}", "company": COMPANY,
					"start_date": f"{year}-01-01", "end_date": f"{year}-12-31",
				}
			)
		if not frappe.db.exists("Fiscal Year", {"year_start_date": f"{year}-01-01", "year_end_date": f"{year}-12-31"}):
			insert(
				dict(doctype="Fiscal Year", year=f"CA {year}", year_start_date=f"{year}-01-01", year_end_date=f"{year}-12-31")
			)
	if not frappe.db.exists("Activity Type", "CA Work"):
		insert(dict(doctype="Activity Type", activity_type="CA Work"))
	if not frappe.db.exists("Salary Component", ACCRUAL_COMPONENT):
		account = frappe.get_doc("Salary Component", "CA Vacation Pay").accounts[0].account
		insert(
			dict(
				doctype="Salary Component", salary_component=ACCRUAL_COMPONENT, salary_component_abbr="CA_VACC",
				type="Earning", ca_type="Vacation Pay", accrual_component=1, depends_on_payment_days=0,
				is_tax_applicable=1, amount_based_on_formula=1, formula="0",
				accounts=[dict(company=COMPANY, account=account)],
			)
		)
	make_structure(HOURLY, ["CA Public Holiday Pay", "CA Vacation Pay"], timesheet=True)
	make_structure(ACCRUED, ["CA Public Holiday Pay", ACCRUAL_COMPONENT], timesheet=True)
	make_structure(SALARIED, ["CA Salary", "CA Public Holiday Pay"], timesheet=False)


def component_row(name):
	c = frappe.get_cached_doc("Salary Component", name)
	fields = (
		"depends_on_payment_days", "amount_based_on_formula", "formula", "is_tax_applicable",
		"accrual_component", "remove_if_zero_valued",
	)
	return dict(salary_component=name, abbr=c.salary_component_abbr, **{f: c.get(f) for f in fields})


def make_structure(name, earnings, timesheet):
	if frappe.db.exists("Salary Structure", name):
		return
	deductions = ["CA Federal Income Tax", "CA Ontario Income Tax", "CA CPP Employee", "CA CPP2 Employee", "CA EI Employee"]
	employer = ["CA CPP Employer", "CA CPP2 Employer", "CA EI Employer"]
	doc = {
		"doctype": "Salary Structure", "__newname": name, "company": COMPANY, "currency": "CAD",
		"payroll_frequency": "Fortnightly", "is_active": "Yes",
		"earnings": [component_row(c) for c in earnings],
		"deductions": [component_row(c) for c in deductions],
		"employer_contributions": [component_row(c) for c in employer],
	}
	if timesheet:
		doc.update(salary_slip_based_on_timesheet=1, salary_component="CA Regular Pay", hour_rate=25)
	insert(doc, submit=True)


class TestCanadaSalarySlip(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_masters()

	def setUp(self):
		frappe.db.savepoint("ca_test")

	def tearDown(self):
		frappe.db.rollback(save_point="ca_test")

	# ---------- helpers ----------
	def employee(self, structure=HOURLY, base=0, **values):
		data = dict(
			doctype="Employee", first_name="Test " + frappe.generate_hash(length=6), company=COMPANY,
			gender="Female", date_of_birth="1990-05-15", date_of_joining="2025-03-03", status="Active",
			ca_province="Ontario",
		)
		data.update(values)
		employee = insert(data)
		insert(
			dict(
				doctype="Salary Structure Assignment", employee=employee.name, company=COMPANY,
				salary_structure=structure, from_date="2026-01-01", currency="CAD", base=base,
			),
			submit=True,
		)
		return employee.name

	def timesheet(self, employee, start, hours_by_day):
		logs = [
			dict(activity_type="CA Work", from_time=f"{add_days(start, offset)} 08:00:00", hours=hours)
			for offset, hours in hours_by_day.items()
		]
		return insert(dict(doctype="Timesheet", company=COMPANY, employee=employee, time_logs=logs), submit=True)

	def fortnight(self, employee, start, hours=8):
		"""Ten working days of ``hours`` each."""
		self.timesheet(employee, start, {d: hours for d in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11)})

	def slip(self, employee, start, pay_date, submit=False):
		return insert(
			dict(
				doctype="Salary Slip", employee=employee, company=COMPANY, posting_date=pay_date,
				start_date=start, end_date=add_days(start, 13), payroll_frequency="Fortnightly",
			),
			submit=submit,
		)

	def amounts(self, slip):
		rows = [*slip.earnings, *slip.deductions, *slip.employer_contributions]
		return {r.abbr: round(r.amount, 2) for r in rows if r.amount}

	def opening(self, employee, **values):
		data = dict(doctype="Canada Opening Balance", employee=employee, year=2026, as_of_pay_date="2026-11-20")
		data.update(values)
		return insert(data)

	def standard_opening(self, employee):
		return self.opening(
			employee, earnings=30000, holiday_pay=500, vacation_paid=1150, vacation_earned=1150,
			cpp=1600, ei=489, income_tax=3800,
		)

	# ---------- tests ----------
	def test_matches_cra_calculator(self):
		employee = self.employee()
		self.fortnight(employee, "2026-11-02")
		slip = self.slip(employee, "2026-11-02", "2026-11-20")
		expected = {
			"CA_REG": 2000, "CA_VAC": 80, "CA_FIT": 173.58, "CA_PIT": 95.33, "CA_CPP": 115.75,
			"CA_EI": 33.90, "CA_ERCPP": 115.75, "CA_EREI": 47.46,
		}
		self.assertEqual(self.amounts(slip), expected)
		self.assertEqual((slip.gross_pay, slip.total_deduction, round(slip.net_pay, 2)), (2080, 418.56, 1661.44))

		slip.save()
		slip.reload()
		self.assertEqual(self.amounts(slip), expected)

	def test_amounts_follow_changed_hours(self):
		employee = self.employee()
		self.fortnight(employee, "2026-11-02", hours=20)
		slip = self.slip(employee, "2026-11-02", "2026-11-27")
		got = self.amounts(slip)
		self.assertEqual(
			(got["CA_FIT"], got["CA_PIT"], got["CA_CPP"], got["CA_EI"]), (823.28, 461.49, 301.39, 84.76)
		)

	def test_opening_balance_flows_into_year_to_date(self):
		employee = self.employee()
		self.standard_opening(employee)
		self.fortnight(employee, "2026-11-16")
		slip = self.slip(employee, "2026-11-16", "2026-12-04")
		stub = get_pay_stub(slip.name)
		ytd = {r.label: round(r.ytd, 2) for r in [*stub.earnings, *stub.deductions]}
		self.assertEqual(ytd["Straight time"], 30350)
		self.assertEqual(ytd["VacPay-Paid Out"], 1230)
		self.assertEqual(ytd["Stat-pay"], 500)
		self.assertEqual(ytd["CPP - Employee"], 1715.75)
		self.assertEqual(ytd["Income Tax"], 4068.91)
		self.assertEqual(round(stub.gross_ytd, 2), 32080)
		self.assertEqual(round(stub.net_ytd, 2), 25772.44)

	def test_annual_maximums_and_cpp2(self):
		employee = self.employee()
		self.opening(employee, earnings=73000, cpp=4200, ei=1100)
		self.fortnight(employee, "2026-11-16")
		got = self.amounts(self.slip(employee, "2026-11-16", "2026-12-04"))
		self.assertEqual((got["CA_CPP"], got["CA_CPP2"], got["CA_EI"]), (30.45, 19.2, 23.07))
		self.assertEqual((got["CA_ERCPP"], got["CA_ERCPP2"], got["CA_EREI"]), (30.45, 19.2, 32.30))

	def test_submitted_slips_count_towards_maximum(self):
		employee = self.employee()
		self.opening(employee, as_of_pay_date="2026-10-30", earnings=60000, cpp=3500, ei=1070)
		self.fortnight(employee, "2026-11-02")
		self.slip(employee, "2026-11-02", "2026-11-20", submit=True)
		self.fortnight(employee, "2026-11-16")
		second = self.slip(employee, "2026-11-16", "2026-12-04")
		# 1,123.07 maximum - 1,070 opening - 33.90 on the first slip
		self.assertEqual(self.amounts(second)["CA_EI"], 19.17)

	def test_new_year_uses_new_rates_and_resets(self):
		employee = self.employee()
		self.opening(employee, earnings=80000, cpp=4230.45, ei=1123.07)
		self.fortnight(employee, "2027-01-11")
		got = self.amounts(self.slip(employee, "2027-01-11", "2027-01-29"))
		self.assertEqual((got["CA_CPP"], got["CA_EI"]), (111.86, 34.11))

	def test_public_holiday_pay_from_history(self):
		employee = self.employee()
		self.opening(
			employee, as_of_pay_date="2026-10-09",
			weekly_history=[
				dict(week_start=add_days("2026-10-12", -7 * n), regular_wages=1000, vacation_pay=40)
				for n in range(1, 5)
			],
		)
		self.fortnight(employee, "2026-10-12")
		got = self.amounts(self.slip(employee, "2026-10-12", "2026-10-30"))
		self.assertEqual(got["CA_STAT"], 208)
		self.assertEqual(got["CA_VAC"], 88.32)

	def test_public_holiday_pay_from_earlier_slips(self):
		employee = self.employee()
		for start, pay in (("2026-09-14", "2026-10-02"), ("2026-09-28", "2026-10-16")):
			self.fortnight(employee, start)
			self.slip(employee, start, pay, submit=True)
		self.fortnight(employee, "2026-10-12")
		got = self.amounts(self.slip(employee, "2026-10-12", "2026-10-30"))
		# 4 weeks x (1,000 + 40) / 20
		self.assertEqual(got["CA_STAT"], 208)

	def test_unknown_history_blocks_holiday_pay(self):
		employee = self.employee()
		self.fortnight(employee, "2026-10-12")
		self.assertRaisesRegex(
			frappe.ValidationError, "earnings for the work week", self.slip, employee, "2026-10-12", "2026-10-30"
		)

	def test_manual_holiday_pay_through_additional_salary(self):
		employee = self.employee()
		insert(
			dict(
				doctype="Additional Salary", employee=employee, company=COMPANY, currency="CAD",
				salary_component="CA Public Holiday Pay", amount=208, payroll_date="2026-10-20",
				overwrite_salary_structure_amount=0,
			),
			submit=True,
		)
		self.fortnight(employee, "2026-10-12")
		slip = self.slip(employee, "2026-10-12", "2026-10-30")
		stat = sum(r.amount for r in slip.earnings if r.abbr == "CA_STAT")
		self.assertEqual((stat, self.amounts(slip)["CA_VAC"], slip.gross_pay), (208, 88.32, 2296.32))
		self.assertEqual(self.amounts(slip)["CA_EI"], 37.43)

	def test_additional_earnings_are_taxed(self):
		employee = self.employee()
		insert(
			dict(
				doctype="Additional Salary", employee=employee, company=COMPANY, currency="CAD",
				salary_component="CA Other Earnings", amount=100, payroll_date="2026-11-10",
			),
			submit=True,
		)
		self.fortnight(employee, "2026-11-02")
		slip = self.slip(employee, "2026-11-02", "2026-11-20")
		self.assertEqual(slip.gross_pay, 2180)
		self.assertEqual(self.amounts(slip)["CA_EI"], 35.53)

	def test_salaried_has_no_extra_holiday_or_vacation(self):
		employee = self.employee(SALARIED, base=52000)
		slip = self.slip(employee, "2026-10-12", "2026-10-30")
		got = self.amounts(slip)
		self.assertEqual(slip.gross_pay, 2000)
		self.assertEqual((got["CA_SAL"], got["CA_EI"]), (2000, 32.60))
		self.assertNotIn("CA_STAT", got)

	def test_accrued_vacation_is_tracked_not_paid(self):
		employee = self.employee(ACCRUED)
		self.fortnight(employee, "2026-11-02")
		slip = self.slip(employee, "2026-11-02", "2026-11-20", submit=True)
		self.assertEqual(slip.gross_pay, 2000)
		self.assertEqual([(r.salary_component, r.amount) for r in slip.accrued_benefits], [(ACCRUAL_COMPONENT, 80)])
		stub = get_pay_stub(slip.name)
		self.assertEqual((stub.vacation_earned, stub.vacation_paid, stub.vacation_balance), (80, 0, 80))

	def test_six_percent_after_five_years_and_contract_rate(self):
		long_service = self.employee(date_of_joining="2020-01-01")
		self.fortnight(long_service, "2026-11-02")
		self.assertEqual(self.amounts(self.slip(long_service, "2026-11-02", "2026-11-20"))["CA_VAC"], 120)
		contract = self.employee(ca_vacation_rate=8)
		self.fortnight(contract, "2026-11-02")
		self.assertEqual(self.amounts(self.slip(contract, "2026-11-02", "2026-11-20"))["CA_VAC"], 160)

	def test_province_is_required(self):
		employee = self.employee(ca_province="")
		self.fortnight(employee, "2026-11-02")
		self.assertRaisesRegex(
			frappe.ValidationError, "Province of Employment", self.slip, employee, "2026-11-02", "2026-11-20"
		)

	def test_pay_stub_and_report(self):
		employee = self.employee()
		self.fortnight(employee, "2026-11-02")
		slip = self.slip(employee, "2026-11-02", "2026-11-20", submit=True)
		html = frappe.get_print("Salary Slip", slip.name, "CA Pay Stub", no_letterhead=1)
		for text in ("Employee Paystub", "1,661.44", "Employer Contributions", "80:00"):
			self.assertIn(text, html)

		from frappe.desk.query_report import run

		result = run("CA PD7A Summary", filters={"company": COMPANY, "from_date": "2026-11-01", "to_date": "2026-11-30"})
		row = result["result"][0]
		self.assertEqual(
			(row["employees"], row["gross"], row["tax"], row["cpp_employer"], row["ei_employer"], row["remittance"]),
			(1, 2080, 268.91, 115.75, 47.46, 581.77),
		)

	def test_payroll_entry_posts_employer_contributions(self):
		employee = self.employee()
		self.fortnight(employee, "2026-11-02")
		company = frappe.get_cached_doc("Company", COMPANY)
		payable = company.default_payroll_payable_account or frappe.db.get_value(
			"Account", {"company": COMPANY, "account_type": "Payable", "is_group": 0, "root_type": "Liability"}
		)
		frappe.db.set_value("Account", payable, "account_type", "Payable")
		entry = frappe.get_doc(
			dict(
				doctype="Payroll Entry", company=COMPANY, posting_date="2026-11-20", currency="CAD",
				exchange_rate=1, payroll_frequency="Fortnightly", start_date="2026-11-02", end_date="2026-11-15",
				salary_slip_based_on_timesheet=1, payroll_payable_account=payable, cost_center=company.cost_center,
			)
		)
		entry.append("employees", {"employee": employee})
		entry.insert()
		entry.submit()
		entry.submit_salary_slips()
		# only the credit rows carry the Payroll Entry reference
		journals = frappe.get_all(
			"Journal Entry Account",
			filters={"reference_name": entry.name, "docstatus": 1},
			pluck="parent",
		)
		lines = frappe.get_all(
			"Journal Entry Account", filters={"parent": ["in", journals]}, fields=["account", "debit", "credit"]
		)
		expense = sum(l.debit for l in lines if l.account.startswith("Employer"))
		owed = sum(l.credit for l in lines if "Employer Contribution" in l.account)
		self.assertEqual((round(expense, 2), round(owed, 2)), (163.21, 163.21))


class TestOtherCompaniesUntouched(IntegrationTestCase):
	def test_non_canadian_slip_is_not_processed(self):
		slip = frappe.new_doc("Salary Slip")
		company = frappe.db.get_value("Company", {"country": ["!=", "Canada"]})
		self.assertTrue(company, "the test site needs a non-Canadian company")
		slip.company = company
		slip._evaluated_components = frappe._dict(deductions=[frappe._dict(salary_component="CA CPP Employee")])
		self.assertIsNone(slip._ca_types())
