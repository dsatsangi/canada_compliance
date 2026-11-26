"""Engine tests. PDOC cases were run on the CRA Payroll Deductions Online Calculator."""

import unittest
from datetime import date, timedelta
from decimal import Decimal

from canada_compliance.payroll.engine import (
	D,
	EmployeeProfile,
	YearToDate,
	compute_deductions,
	cpp_months,
	public_holiday_pay,
	vacation_rate,
)
from canada_compliance.setup.rates import RATES

BY_KEY = {(r["jurisdiction"], r["effective_from"][:4]): r for r in RATES}
EMPLOYEE = EmployeeProfile(date_of_birth=date(1990, 5, 15))


def run(earnings, pay_date=date(2026, 11, 20), ytd=None, employee=EMPLOYEE, **kwargs):
	year = str(pay_date.year)
	return compute_deductions(
		earnings=earnings,
		pay_date=pay_date,
		periods=26,
		employee=employee,
		ytd=ytd or YearToDate(),
		federal=BY_KEY[("Federal", year)],
		provincial=BY_KEY[("Ontario", year)],
		**kwargs,
	)


class TestDeductions(unittest.TestCase):
	def assert_amounts(self, result, **expected):
		for key, value in expected.items():
			self.assertEqual(getattr(result, key), Decimal(value), key)

	def test_pdoc_biweekly_2080(self):
		result = run(2080)
		self.assert_amounts(
			result, federal_tax="173.58", provincial_tax="95.33", cpp="115.75", cpp2="0", ei="33.90",
			employer_cpp="115.75", employer_ei="47.46",
		)
		self.assertEqual(result.remittance, Decimal("581.77"))

	def test_pdoc_biweekly_5200(self):
		self.assert_amounts(
			run(5200, date(2026, 11, 27)),
			federal_tax="823.28", provincial_tax="461.49", cpp="301.39", ei="84.76",
		)

	def test_annual_maximums(self):
		ytd = YearToDate(pensionable=D(73000), cpp=D(4200), ei=D(1100))
		self.assert_amounts(run(2080, ytd=ytd), cpp="30.45", ei="23.07", cpp2="19.20")

	def test_nothing_after_maximums(self):
		ytd = YearToDate(pensionable=D(90000), cpp=D("4230.45"), cpp2=D(416), ei=D("1123.07"))
		self.assert_amounts(run(2080, ytd=ytd), cpp="0", cpp2="0", ei="0")

	def test_no_cpp2_on_first_pay_of_year(self):
		self.assert_amounts(run(6500), cpp2="0")

	def test_2027_rates(self):
		self.assert_amounts(run(2080, date(2027, 1, 8)), cpp="111.86", ei="34.11")

	def test_exemptions(self):
		employee = EmployeeProfile(date_of_birth=date(1995, 1, 1), cpp_exempt=True, ei_exempt=True)
		self.assert_amounts(run(2080, employee=employee), cpp="0", ei="0", employer_ei="0")

	def test_additional_tax(self):
		employee = EmployeeProfile(date_of_birth=date(1990, 5, 15), additional_tax=D(25))
		self.assert_amounts(run(2080, employee=employee), federal_tax="198.58")

	def test_low_income_pays_no_tax(self):
		self.assert_amounts(run(400), federal_tax="0", provincial_tax="0")

	def test_cpp_age_limits(self):
		self.assertEqual(cpp_months(date(2008, 6, 15), date(2026, 6, 30)), (6, False))
		self.assertEqual(cpp_months(date(2008, 6, 15), date(2026, 7, 10)), (6, True))
		self.assertEqual(cpp_months(date(1956, 3, 1), date(2026, 4, 10)), (3, False))
		self.assertEqual(cpp_months(date(2010, 1, 1), date(2026, 4, 10)), (0, False))


class TestPayRules(unittest.TestCase):
	def test_vacation_rate(self):
		self.assertEqual(vacation_rate(0, date(2025, 3, 3), date(2026, 11, 20)), Decimal(4))
		self.assertEqual(vacation_rate(0, date(2021, 1, 1), date(2026, 11, 20)), Decimal(6))
		self.assertEqual(vacation_rate(8, date(2025, 3, 3), date(2026, 11, 20)), Decimal(8))

	def test_public_holiday_pay(self):
		start = date(2026, 10, 12)
		weekly = {start - timedelta(weeks=n): (1000, 40) for n in range(1, 5)}
		self.assertEqual(public_holiday_pay(start, start, weekly), Decimal("208.00"))
		with self.assertRaises(KeyError):
			public_holiday_pay(start + timedelta(days=7), start, weekly)


if __name__ == "__main__":
	unittest.main()
