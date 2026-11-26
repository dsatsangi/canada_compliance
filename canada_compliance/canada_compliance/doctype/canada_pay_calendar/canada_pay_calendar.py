# Copyright (c) 2026, Finclusive Tech and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import formatdate, getdate

from canada_compliance.payroll.pay_calendar import process_calendar


class CanadaPayCalendar(Document):
	def validate(self):
		self.validate_accounts()
		self.validate_periods()

	def validate_accounts(self):
		if frappe.get_cached_value("Company", self.company, "country") != "Canada":
			frappe.throw(_("{0} is not a Canadian company").format(self.company))
		account = frappe.db.get_value(
			"Account", self.payroll_payable_account, ["company", "account_type"], as_dict=True
		)
		if account.company != self.company or account.account_type != "Payable":
			frappe.throw(_("Payroll Payable Account must be a Payable account of {0}").format(self.company))
		if frappe.db.get_value("Cost Center", self.cost_center, "company") != self.company:
			frappe.throw(_("Cost Center must belong to {0}").format(self.company))

	def validate_periods(self):
		rows = sorted(self.periods, key=lambda r: getdate(r.start_date))
		for index, row in enumerate(rows, 1):
			row.idx = index
		self.set("periods", rows)

		previous_end = None
		for row in self.periods:
			label = _("Row {0} ({1})").format(row.idx, formatdate(row.start_date))
			start, end = getdate(row.start_date), getdate(row.end_date)
			run, pay = getdate(row.run_date), getdate(row.pay_date)
			if end < start:
				frappe.throw(_("{0}: End Date is before Start Date").format(label))
			if previous_end and start <= previous_end:
				frappe.throw(_("{0}: overlaps the previous period").format(label))
			if run > pay or pay < start:
				frappe.throw(_("{0}: dates must satisfy Start Date and Pay Run Date on or before Pay Date").format(label))
			if pay.year != self.year:
				frappe.throw(_("{0}: Pay Date is not in {1}").format(label, self.year))
			previous_end = end

	@frappe.whitelist()
	def create_due_entries(self):
		self.check_permission("write")
		frappe.has_permission("Payroll Entry", "create", throw=True)
		return process_calendar(self, manual=True)
