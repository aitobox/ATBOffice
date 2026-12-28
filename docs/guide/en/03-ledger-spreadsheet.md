# Chapter 3: Ledger — Spreadsheets & Data

**Ledger** is ATBOffice's spreadsheet editor — snappy, clear, and built for real-world numbers, whether you are balancing a household budget or checking a 60-month loan schedule.

![Ledger spreadsheet open with the Loan Amortization Schedule template](images/ledger-overview.png)
*Ledger running the Loan Amortization Schedule template with live PMT calculations, currency formatting, and clean row/column headers.*

---

## Getting Around Ledger

- **Formula Bar**: Shows the raw text or formula behind the selected cell (such as `=PMT(...)`) while the grid shows the calculated result.
- **Formatting Toolbar**: One-click currency (`$`), percent (`%`), comma separators, decimal precision, alignment, borders, and cell fill colors.
- **Sheet Tabs**: Switch between worksheets at the bottom-left, or add and rename sheets for different months or categories.
- **Status Bar**: Displays mode indicators (`Ready`, `CAPS`, `NUM`, `SCRL`) and keeps your workspace grounded.

---

## Formulas & Everyday Calculations

- **Start with `=`**: Type `=SUM(B2:B10)` or `=AVERAGE(C2:C10)` directly into any cell, or click the **AutoSum (`Σ`)** / **Function Wizard** button if you aren't sure of a function's exact arguments.
- **Cross-sheet calculations**: Reference totals from another tab (`=Summary!B4`) and Ledger updates dependent cells automatically whenever source numbers change.
- **Smart Auto-Fill**: Drag the small handle at the bottom-right corner of a selected cell to continue dates, days of the week, numbered sequences, or copy formulas down a whole column in one swipe.
- **In-cell rich text & formatting**: Highlight important totals with custom fonts, accounting/currency formats, percentages, and dates.

![Ledger formula engine showcase displaying live reference shifting, F4 assist, and live charts](images/showcase-ledger-formulas.jpg)
*Powered by 520+ formula functions with live reference shifting, `F4` reference-toggling assist, live charts, and worksheet protection.*

---

## Organize, Visualize & Analyze

- **Sort & Custom Filter**: Put tables in A–Z or highest-to-lowest order, or hide rows that don't match your filter criteria.
- **Freeze Panes**: Lock your top header row or left label column in place so you never lose track of what a number means while scrolling down large sheets.
- **Conditional Formatting**: Automatically highlight overdue dates, top expenses, or negative balances with color rules.
- **Data Validation**: Turn cells into clean dropdown pickers (for example, `Pending` / `In Progress` / `Done`) to prevent typos.
- **Charts & PivotTables**: Turn raw columns into visual charts, or summarize thousands of rows in seconds with **PivotTables**.

---

## Formats & Compatibility

- **Lossless `.xlsx` round-tripping**: Open and save modern Excel workbooks while keeping untouched XML parts intact.
- **Legacy `.xls` support**: Still have older `.xls` files from years ago? Ledger opens them smoothly so you can work with them and save forward.
- **Encrypted workbooks**: Supports password-protected spreadsheets for sensitive budgets and payroll sheets.

---

## 8 Built-in Ledger Templates

Find all of these in **Start Center → Template Gallery**:

- **Finance & Billing**: *Loan Amortization Schedule*, *Personal Monthly Budget*, *Travel Expense Report*, *Sales Invoice*
- **Work & Planning**: *Time Card*, *Project Task Tracker*, *Shopping List*, *Weekly schedule*

![ATBOffice Start Center Template Gallery showing built-in Ledger spreadsheet templates](images/start-center-ledger-templates.jpg)
*Browse Ledger templates directly in the Start Center Template Gallery — from blank workbooks to loan schedules, expense reports, monthly budgets, and task trackers.*
