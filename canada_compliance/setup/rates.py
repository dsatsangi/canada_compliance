"""Rate data seeded into ``Canada Payroll Rate``.

Source: CRA T4127, 124th edition, Chapter 8 tables for 2026 (8.22-8.28) and
2027 (8.1-8.7, 8.18), plus the Ontario formulas in Chapter 4. Federal basic
personal amount for 2026 and the Ontario health premium bands are confirmed by
the CRA Payroll Deductions Online Calculator test cases where they apply.
"""


def _brackets(*rows):
	return [{"income_over": a, "rate": r, "constant": k} for a, r, k in rows]


# Ontario health premium (not indexed)
HEALTH_PREMIUM = [
	{"income_over": a, "base_amount": b, "rate": r, "maximum": m}
	for a, b, r, m in (
		(20000, 0, 6, 300),
		(36000, 300, 6, 450),
		(48000, 450, 25, 600),
		(72000, 600, 25, 750),
		(200000, 750, 25, 900),
	)
]

RATES = [
	{
		"jurisdiction": "Federal",
		"effective_from": "2026-01-01",
		"brackets": _brackets(
			(0, 14, 0), (58523, 20.5, 3804), (117045, 26, 10241), (181440, 29, 15685), (258482, 33, 26024)
		),
		"basic_personal_amount": 16452,
		"bpa_minimum": 14829,
		"bpa_reduction_start": 181440,
		"bpa_reduction_end": 258482,
		"employment_amount": 1501,
		"ympe": 74600,
		"yampe": 85000,
		"cpp_basic_exemption": 3500,
		"cpp_rate": 5.95,
		"cpp_base_rate": 4.95,
		"cpp_max": 4230.45,
		"cpp_base_max": 3519.45,
		"cpp2_rate": 4,
		"cpp2_max": 416,
		"ei_rate": 1.63,
		"ei_max": 1123.07,
		"ei_employer_multiplier": 1.4,
	},
	{
		"jurisdiction": "Ontario",
		"effective_from": "2026-01-01",
		"brackets": _brackets(
			(0, 5.05, 0), (53891, 9.15, 2210), (107785, 11.16, 4376), (150000, 12.16, 5876), (220000, 13.16, 8076)
		),
		"basic_personal_amount": 12989,
		"surtax_threshold_1": 5818,
		"surtax_rate_1": 20,
		"surtax_threshold_2": 7446,
		"surtax_rate_2": 36,
		"tax_reduction_amount": 300,
		"health_premium": HEALTH_PREMIUM,
	},
	{
		"jurisdiction": "Federal",
		"effective_from": "2027-01-01",
		"brackets": _brackets(
			(0, 14, 0), (60044, 20.5, 3903), (120088, 26, 10508), (186157, 29, 16092), (265203, 33, 26701)
		),
		"basic_personal_amount": 16879,
		"bpa_minimum": 15214,
		"bpa_reduction_start": 186157,
		"bpa_reduction_end": 265203,
		"employment_amount": 1540,
		"ympe": 76700,
		"yampe": 87400,
		"cpp_basic_exemption": 3500,
		"cpp_rate": 5.75,
		"cpp_base_rate": 4.75,
		"cpp_max": 4209,
		"cpp_base_max": 3477,
		"cpp2_rate": 4,
		"cpp2_max": 428,
		"ei_rate": 1.64,
		"ei_max": 1161.12,
		"ei_employer_multiplier": 1.4,
	},
	{
		"jurisdiction": "Ontario",
		"effective_from": "2027-01-01",
		"brackets": _brackets(
			(0, 5.05, 0), (55023, 9.15, 2256), (110049, 11.16, 4468), (150000, 12.16, 5968), (220000, 13.16, 8168)
		),
		"basic_personal_amount": 13261,
		"surtax_threshold_1": 5940,
		"surtax_rate_1": 20,
		"surtax_threshold_2": 7603,
		"surtax_rate_2": 36,
		"tax_reduction_amount": 306,
		"health_premium": HEALTH_PREMIUM,
	},
]
