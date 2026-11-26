// Copyright (c) 2026, Finclusive Tech and contributors
// For license information, please see license.txt

frappe.ui.form.on("Canada Pay Calendar", {
	setup(frm) {
		frm.set_query("payroll_payable_account", () => ({
			filters: { company: frm.doc.company, account_type: "Payable", is_group: 0 },
		}));
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
	},

	company(frm) {
		if (!frm.doc.company) return;
		frappe.db
			.get_value("Company", frm.doc.company, ["default_payroll_payable_account", "cost_center"])
			.then(({ message }) => {
				frm.set_value("payroll_payable_account", message.default_payroll_payable_account);
				frm.set_value("cost_center", message.cost_center);
			});
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Create Due Payroll Entries"), () => {
			frm.call("create_due_entries").then(({ message }) => {
				const links = (message || []).map((name) => frappe.utils.get_form_link("Payroll Entry", name, true));
				frappe.msgprint(
					links.length
						? __("Created draft Payroll Entries: {0}", [links.join(", ")])
						: __("Nothing to create: no period is due today, or its entries already exist.")
				);
				frm.reload_doc();
			});
		});
	},
});
