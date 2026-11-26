# Canada Compliance

Canadian (Ontario) payroll for Frappe HR v16, using the CRA T4127 Option 1 formulas.

## What it adds
- **Canada Payroll Rate** - federal and Ontario rates per effective date (2026 and 2027 seeded).
- **Canada Opening Balance** - year-to-date pay made outside the ERP, plus weekly history for public holiday pay.
- Employee fields: province, contract vacation rate, CPP/EI exemption, TD1 claims, additional tax.
- Salary Component field: **Canada Statutory Type**.
- Salary Slip calculation: CPP, CPP2, EI, income tax, employer contributions, vacation pay, public holiday pay.
- **Canada Pay Calendar** - pay periods of a year; a draft Payroll Entry is created on each pay run date.
- Print format **CA Pay Stub** and report **CA PD7A Summary**.

Everything else is stock: Salary Component, Salary Structure, Salary Structure Assignment, Payroll Entry,
Timesheet, Additional Salary, Holiday List. Slips of non-Canadian companies are not touched.

## Install
```bash
bench get-app <repository url>
bench --site <site> install-app canada_compliance
bench --site <site> execute canada_compliance.setup.company.setup_company --kwargs "{'company': '<company>'}"
```
`setup_company` creates the `CA ...` salary components, missing accounts and an Ontario holiday list.

## Configure
1. Assign the holiday list to the company (**Holiday List Assignment**).
2. Employee: set Province of Employment, date of birth, date of joining.
3. **Salary Structure** (Fortnightly, CAD):
   - Hourly: tick *Salary Slip Based on Timesheet*, wage component `CA Regular Pay`, set the hour rate.
     Earnings: `CA Public Holiday Pay`, `CA Vacation Pay`.
   - Salaried: earnings `CA Salary` (formula `base / 26`) and `CA Public Holiday Pay`.
     Add `CA Vacation Pay` only if the contract pays it on top of salary.
   - Deductions: Federal Income Tax, Ontario Income Tax, CPP, CPP2, EI.
   - Employer Contributions: CPP, CPP2, EI.
4. **Salary Structure Assignment** per employee (`base` = annual salary for salaried staff).
5. **Canada Opening Balance** for anyone already paid this year outside the ERP.
6. Logo and company number on the pay stub come from Company (logo, registration details, website, address).

Accrued vacation: use a Vacation Pay component marked *Accrual Component* instead of `CA Vacation Pay`.

## Pay calendar
Create a **Canada Pay Calendar** per company, year and frequency, with one row per pay period: start, end, pay run
date and pay date (forms deadline and bank transmit date are optional notes). Use Data Import to load rows in bulk.

- A daily job creates **draft** Payroll Entries from the pay run date up to the pay date; nothing is submitted.
- Hourly (timesheet) and salaried employees get separate entries. Employees come from submitted salary structure
  assignments whose payroll payable account matches the calendar.
- Every hourly employee with a matching assignment is listed, with or without timesheets: remove those not paid.
- Employees whose Canada Opening Balance already includes that pay date are left out.
- The job handles a period once. After deleting or cancelling a draft, use **Create Due Payroll Entries**.
- The scheduler must be enabled on the site.

## Each pay
Submit timesheets, open the draft **Payroll Entry** (or create one with posting date = payment date), review, submit.
Employer contribution journal entries are posted only through Payroll Entry. Submit slips in pay-date order.
Use **Additional Salary** for overtime premium, other pay, or a manual holiday pay amount (leave
*Overwrite Salary Structure Amount* unticked).

## Each January / July
Add a **Canada Payroll Rate** record per jurisdiction from the new T4127 edition. A payment year without its
own record is rejected.

## Limits
- Ontario only. Weekly, fortnightly, semi-monthly and monthly pay.
- Bonuses and retroactive pay are taxed as periodic pay (CRA bonus method not implemented).
- Dependant tax reduction (factor Y), labour-sponsored fund credits and annual deductions are not supported.
- All taxable earnings are also treated as pensionable and insurable.
- Public holiday premium pay for work on the holiday is entered manually.
- No T4 or Record of Employment output.

## Tests
```bash
bench --site <test site> run-tests --app canada_compliance
```
The two November 2026 reference cases in the tests were checked on the CRA Payroll Deductions Online Calculator.

License: GPL-3.0
