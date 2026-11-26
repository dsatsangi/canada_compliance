"""CRA payroll deduction formulas (T4127, Option 1) and Ontario pay rules.

Pure Python: no Frappe imports, so it can be tested on its own. Rates are passed
in as plain dicts (see ``canada_compliance.setup.rates``); nothing is hard-coded
per year. Percent values are stored as percentages (5.95 means 5.95 %).
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CENT = Decimal("0.01")


def D(value):
	return Decimal(str(value or 0))


def money(value):
	"""Round half up to cents, as CRA does."""
	return D(value).quantize(CENT, rounding=ROUND_HALF_UP)


def pct(value):
	return D(value) / 100


@dataclass
class YearToDate:
	pensionable: Decimal = ZERO
	cpp: Decimal = ZERO
	cpp2: Decimal = ZERO
	ei: Decimal = ZERO


@dataclass
class EmployeeProfile:
	date_of_birth: date
	td1_federal: Decimal = ZERO  # 0 = basic personal amount of the year
	td1_provincial: Decimal = ZERO
	additional_tax: Decimal = ZERO
	cpp_exempt: bool = False
	ei_exempt: bool = False


@dataclass
class Deductions:
	cpp: Decimal = ZERO
	cpp2: Decimal = ZERO
	ei: Decimal = ZERO
	federal_tax: Decimal = ZERO
	provincial_tax: Decimal = ZERO
	employer_cpp: Decimal = ZERO
	employer_cpp2: Decimal = ZERO
	employer_ei: Decimal = ZERO

	@property
	def remittance(self):
		return (
			self.federal_tax
			+ self.provincial_tax
			+ self.cpp
			+ self.employer_cpp
			+ self.cpp2
			+ self.employer_cpp2
			+ self.ei
			+ self.employer_ei
		)


def cpp_months(date_of_birth, pay_date):
	"""Return (pensionable months in the year, whether this payment is pensionable).

	Contributions start the month after the 18th birthday and stop after the month
	of the 70th birthday.
	"""
	age = pay_date.year - date_of_birth.year
	if age < 18 or age > 70:
		return 0, False
	if age == 18:
		return 12 - date_of_birth.month, pay_date.month > date_of_birth.month
	if age == 70:
		return date_of_birth.month, pay_date.month <= date_of_birth.month
	return 12, True


def _bracket(annual, brackets):
	rate, constant = ZERO, ZERO
	for row in brackets:
		if annual > D(row["income_over"]):
			rate, constant = pct(row["rate"]), D(row["constant"])
	return rate, constant


def _health_premium(annual, bands):
	premium = ZERO
	for band in bands:
		if annual > D(band["income_over"]):
			premium = min(
				D(band["maximum"]),
				D(band["base_amount"]) + pct(band["rate"]) * (annual - D(band["income_over"])),
			)
	return money(premium)


def compute_deductions(
	*, earnings, pay_date, periods, employee, ytd, federal, provincial, pretax_deductions=0
):
	"""Statutory deductions for one periodic payment.

	earnings: taxable = pensionable = insurable earnings of this payment
	pretax_deductions: factor F (RPP, RRSP and similar deducted at source)
	"""
	earnings = money(earnings)
	periods = int(periods)
	result = Deductions()

	months, pensionable_now = cpp_months(employee.date_of_birth, pay_date)
	if employee.cpp_exempt:
		months, pensionable_now = 0, False

	cpp_cap = money(D(federal["cpp_max"]) * months / 12)
	cpp2_cap = money(D(federal["cpp2_max"]) * months / 12)

	if pensionable_now and earnings > 0:
		exemption = (D(federal["cpp_basic_exemption"]) / periods).quantize(CENT, rounding=ROUND_DOWN)
		due = money(pct(federal["cpp_rate"]) * (earnings - exemption))
		result.cpp = max(ZERO, min(cpp_cap - ytd.cpp, due))

		threshold = max(ytd.pensionable, D(federal["ympe"]) * months / 12)
		due2 = money((ytd.pensionable + earnings - threshold) * pct(federal["cpp2_rate"]))
		result.cpp2 = max(ZERO, min(cpp2_cap - ytd.cpp2, due2))

	ei_max = D(federal["ei_max"])
	if not employee.ei_exempt and earnings > 0:
		result.ei = max(ZERO, min(ei_max - ytd.ei, money(pct(federal["ei_rate"]) * earnings)))

	result.employer_cpp = result.cpp
	result.employer_cpp2 = result.cpp2
	result.employer_ei = money(result.ei * D(federal["ei_employer_multiplier"]))

	result.federal_tax, result.provincial_tax = _income_tax(
		earnings, D(pretax_deductions), periods, employee, ytd, result, federal, provincial,
		months, cpp_cap,
	)
	result.federal_tax += money(employee.additional_tax)
	return result


def _income_tax(
	earnings, pretax, periods, employee, ytd, result, federal, provincial, months, cpp_cap
):
	enhanced_rate = D(federal["cpp_rate"]) - D(federal["cpp_base_rate"])
	f5 = money(result.cpp * enhanced_rate / D(federal["cpp_rate"]) + result.cpp2)
	annual = money(periods * (earnings - pretax - f5))
	if annual <= 0:
		return ZERO, ZERO

	# annualised CPP (base part) and EI used for the tax credits
	base_max = D(federal["cpp_base_max"]) * months / 12
	cpp_credit = min(
		periods * result.cpp * D(federal["cpp_base_rate"]) / D(federal["cpp_rate"]), base_max
	)
	if cpp_cap > 0 and ytd.cpp + result.cpp >= cpp_cap:
		cpp_credit = base_max
	ei_max = D(federal["ei_max"])
	ei_credit = min(periods * result.ei, ei_max)
	if ytd.ei + result.ei >= ei_max:
		ei_credit = ei_max

	# federal
	claim = D(employee.td1_federal)
	if not claim:
		high = D(federal["basic_personal_amount"])
		low = D(federal["bpa_minimum"])
		start = D(federal["bpa_reduction_start"])
		end = D(federal["bpa_reduction_end"])
		if annual <= start:
			claim = high
		elif annual >= end:
			claim = low
		else:
			claim = money(high - (annual - start) * ((high - low) / (end - start)))
	rate, constant = _bracket(annual, federal["brackets"])
	low_rate = pct(federal["brackets"][0]["rate"])
	k1 = money(low_rate * claim)
	k2 = money(low_rate * (cpp_credit + ei_credit))
	k4 = money(min(low_rate * periods * earnings, low_rate * D(federal["employment_amount"])))
	t1 = money(max(ZERO, rate * annual - constant - k1 - k2 - k4))

	# provincial (Ontario)
	claim_p = D(employee.td1_provincial) or D(provincial["basic_personal_amount"])
	rate_p, constant_p = _bracket(annual, provincial["brackets"])
	low_p = pct(provincial["brackets"][0]["rate"])
	t4 = money(
		max(
			ZERO,
			rate_p * annual
			- constant_p
			- money(low_p * claim_p)
			- money(low_p * (cpp_credit + ei_credit)),
		)
	)
	surtax = ZERO
	for n in ("1", "2"):
		threshold = D(provincial.get("surtax_threshold_" + n))
		if threshold and t4 > threshold:
			surtax += pct(provincial["surtax_rate_" + n]) * (t4 - threshold)
	surtax = money(surtax)
	premium = _health_premium(annual, provincial.get("health_premium") or [])
	reduction_base = D(provincial.get("tax_reduction_amount"))
	reduction = money(max(ZERO, min(t4 + surtax, 2 * reduction_base - (t4 + surtax))))
	t2 = money(max(ZERO, t4 + surtax + premium - reduction))

	return money(t1 / periods), money(t2 / periods)


def vacation_rate(contract_rate, date_of_joining, pay_date):
	"""Ontario minimum is 4 %, 6 % from five years of service. A higher contract rate wins."""
	years = 0
	if date_of_joining:
		years = pay_date.year - date_of_joining.year
		if (pay_date.month, pay_date.day) < (date_of_joining.month, date_of_joining.day):
			years -= 1
	return max(D(contract_rate), D(6 if years >= 5 else 4))


def work_week_start(period_start, day):
	"""Start of the 7-day work week containing ``day``, aligned to the pay period start."""
	return period_start + timedelta(days=((day - period_start).days // 7) * 7)


def public_holiday_pay(holiday, period_start, weekly):
	"""Ontario ESA: (regular wages + vacation pay of the 4 work weeks before the
	holiday's work week) / 20.

	weekly: {week start: (regular wages, vacation pay)} for every week whose
	earnings are known. Raises KeyError naming the first unknown week.
	"""
	holiday_week = work_week_start(period_start, holiday)
	total = ZERO
	for back in (4, 3, 2, 1):
		wages, vacation = weekly[holiday_week - timedelta(weeks=back)]
		total += D(wages) + D(vacation)
	return money(total / 20)
