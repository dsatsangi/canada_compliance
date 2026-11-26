# Copyright (c) 2026, Finclusive Tech and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class CanadaPayrollRate(Document):
	def validate(self):
		# the calculation walks these tables from the lowest threshold up
		for table in ("brackets", "health_premium"):
			rows = sorted(self.get(table), key=lambda r: flt(r.income_over))
			for index, row in enumerate(rows, 1):
				row.idx = index
			self.set(table, rows)
		if not self.brackets or flt(self.brackets[0].income_over) != 0:
			frappe.throw(_("The first tax bracket must start at 0"))
		required = ["basic_personal_amount"]
		if self.jurisdiction == "Federal":
			required += [
				"bpa_minimum", "bpa_reduction_start", "bpa_reduction_end", "employment_amount", "ympe",
				"cpp_basic_exemption", "cpp_rate", "cpp_base_rate", "cpp_max", "cpp_base_max", "cpp2_rate",
				"cpp2_max", "ei_rate", "ei_max", "ei_employer_multiplier",
			]
		for field in required:
			if flt(self.get(field)) <= 0:
				frappe.throw(_("{0} is required").format(_(self.meta.get_label(field))))
