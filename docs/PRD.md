<!-- Converted from "Product Requirements Document.docx" on 2026-12-04. The PRD is still under review; edit this file, not the .docx, from now on. -->

**Product Requirements Document (PRD)**

**1.0 Product overview (ProfitPilot – still under review)**

ProfitPilot is a business intelligence platform that transforms messy operational data into clear profit insight automatically. This is not a dashboard or a template. It’s the profit operating system for business owners who are tired of guessing or underutilizing what is hidden beneath their data. It’s built as a web-based Business Intelligence and Automated Reporting Platform where you plug in your data and get your business insight. The starting industry or sector is the restaurants and hospitality before moving to other sectors.

**1.1 Product vision**

To provide businesses with an accessible platform where they can upload their operational data and receive structured reports, interactive dashboards and actionable business insights without having to employ a dedicated data analyst.

The platform will start by serving restaurants, while its underlying architecture will support the addition of reporting solutions for other industries.

**1.2 Problem statement**

Many small and medium-sized businesses generate data through their daily operations but lack the technical capacity to transform that data into useful business intelligence.

They often struggle to answer questions such as:

- How much revenue are we generating?

- Which products or services perform best?

- Which customers contribute most to revenue?

- Where are we losing money?

- How efficiently are our operations running?

- What has changed compared with previous periods?

- What decisions should management make based on the data?

The platform should simplify this process.

**1.3 Product objectives**

1.  Allow businesses to upload their operational data.

2.  Validate and prepare uploaded data for analysis.

3.  Automatically process data using predefined analytical models.

4.  Generate interactive dashboards and management reports.

5.  Present business insights in understandable language.

6.  Allow users to export and share reports.

7.  Support multiple businesses, users and reporting sectors.

**2. Product architecture: The bigger picture**

Although restaurants are the first target market, the system must not be designed as a restaurant-only application. The platform should have two major architectural layers.

**Layer A: Shared platform infrastructure**

This is the common engine that every industry will use.

It should include:

- User registration and authentication.

- Business accounts and workspaces.

- Data upload and ingestion.

- Data validation and quality checks.

- Data preparation and processing.

- Reporting engine.

- Dashboard and visualization engine.

- Report storage and retrieval.

- Export functionality.

- Subscription and access management.

- Administrative management.

**Layer B: Industry-specific reporting modules**

Each industry has its own data structure, KPIs, calculations and reporting requirements.

The first module will be **Restaurant Intelligence**.

Future modules may include:

| **Industry**         | **Possible reporting solutions**                                    |
|----------------------|---------------------------------------------------------------------|
| Human Resources      | Workforce analytics, employee performance, turnover                 |
| NGOs and Development | Donor reporting, project performance, expenditure and beneficiaries |
| Retail               | Sales, inventory, customer and product performance                  |
| Education            | Student performance, enrolment and institutional operations         |
| Logistics            | Delivery performance, turnaround time, route and cost analysis      |
| Energy               | Production, operational performance and revenue reporting           |

Each module should have its own analytical logic without requiring the entire platform to be rebuilt.

**Architectural principle:** Shared infrastructure, separate industry-specific analytical modules.

**3. Target users**

**Primary users**

- Restaurant owners.

- Restaurant managers.

- Operations managers.

- Finance and administrative managers.

- Multi-outlet restaurant operators.

**Secondary users**

- Business consultants.

- Business analysts.

- Management teams.

- Accountants and reporting professionals.

**User roles**

| **Role**               | **Permissions**                                              |
|------------------------|--------------------------------------------------------------|
| Platform Administrator | Manage the platform, users, modules and system settings      |
| Business Owner         | Manage business workspace, datasets, reports and team access |
| Business Manager       | View reports and perform permitted reporting activities      |
| Analyst                | Upload data, manage datasets and generate reports            |
| Viewer                 | View authorized dashboards and reports                       |

**4. Restaurant Intelligence: Initial product module**

The restaurant module should help businesses understand their financial performance, sales, customers, products and operational activities.

**4.1 Reporting categories**

**A. Sales performance**

- Total revenue.

- Total orders.

- Average order value.

- Revenue by day, week and month.

- Revenue by outlet.

- Revenue trends.

- Order status analysis.

**B. Product performance**

- Best-selling products.

- Lowest-performing products.

- Product revenue contribution.

- Product category performance.

- Product sales trends.

**C. Customer intelligence**

- Total customers.

- New versus returning customers.

- Customer purchase frequency.

- Customer spending patterns.

- Highest-value customers.

**D. Outlet performance**

- Revenue by outlet.

- Orders by outlet.

- Average order value by outlet.

- Outlet performance comparisons.

**E. Expenses and profitability**

- Total expenses.

- Expense categories.

- Expense trends.

- Revenue versus expenses.

- Gross profit and margins where reliable product cost data is available.

**F. Inventory and procurement**

- Stock movement.

- Inventory levels.

- Purchase trends.

- Stock consumption.

- Potential stock shortages.

- Inventory discrepancies.

The system must not present revenue as profit. Profitability metrics should only be calculated when the required cost information is available and sufficiently reliable.

**4.2 Reporting interface**

The restaurant dashboard should provide:

- An executive overview.

- KPI cards.

- Interactive charts.

- Date filters.

- Outlet filters.

- Product and category filters.

- Customer filters where applicable.

- Comparisons between reporting periods.

- Drill-down into relevant records.

- Exportable reports.

The interface should be clean and accessible to users without technical or analytical backgrounds.

**5. User journey**

The expected user journey is:

1.  User visits the platform.

2.  User creates an account.

3.  User creates or joins a business workspace.

4.  User selects the Restaurant Intelligence module.

5.  User uploads their restaurant data.

6.  The system examines the uploaded files.

7.  The system displays a data-quality summary.

8.  User resolves or confirms any required data mappings.

9.  The system processes the data.

10. The reporting engine generates the dashboards.

11. User accesses the report and explores the results.

12. User exports or shares the report.

The system should clearly communicate the status of every processing stage.

**6. Data ingestion and management**

**6.1 Initial supported input formats**

For the MVP:

- Excel workbooks (.xlsx).

- CSV files (.csv).

The initial restaurant solution should support structured data covering areas such as:

- Orders.

- Order items.

- Products.

- Customers.

- Outlets.

- Expenses.

- Purchases.

- Inventory.

- Stock movements.

- Ingredients and recipes, where available.

The system should be able to handle multiple related tables rather than assuming that all business data will exist in one flat spreadsheet.

**6.2 Data upload**

Users should be able to:

- Upload one or multiple files.

- See uploaded file names and sizes.

- View available worksheets and columns.

- Preview uploaded records.

- Replace or remove uploaded files before processing.

- Save datasets for subsequent reporting periods.

**6.3 Data validation**

The platform should check for:

- Missing required fields.

- Duplicate records.

- Invalid dates.

- Incorrect numerical values.

- Inconsistent categories.

- Missing relationships between tables.

- Unexpected column names.

- Invalid or incompatible data formats.

The platform should distinguish between acceptable missing values and actual data errors. It should not silently delete records or modify source data.

**6.4 Data mapping**

Different businesses may use different column names for the same information.

For example:

- Order_Date and Transaction_Date.

- Product_Name and Item_Name.

- Net_Revenue and Sales_Amount.

The system should eventually allow users to map their columns to the fields required by the reporting module.

For the first MVP, a predefined restaurant data structure and guided field mapping are acceptable. Fully automatic recognition of arbitrary business datasets is not a launch requirement.

**6.5 Data quality feedback**

After upload, the user should receive a summary showing:

- Number of records received.

- Number of valid records.

- Number of records with warnings.

- Number of records requiring correction.

- Missing or unmatched fields.

- Recommended corrective actions.

Where possible, problematic records should be flagged or isolated rather than silently discarded.

**7. Reporting and analytical engine**

The platform should separate data processing from dashboard presentation.

The analytical engine should:

1.  Receive validated data.

2.  Apply the appropriate industry-specific calculations.

3.  Generate reporting metrics.

4.  Prepare aggregated results.

5.  Supply results to the visualization layer.

6.  Retain sufficient processing information for traceability.

For the restaurant module, calculations should cover the reporting categories described in Section 4.

**Reporting periods**

Users should be able to view:

- Daily reports.

- Weekly reports.

- Monthly reports.

- Quarterly reports.

- Annual reports.

- Custom date ranges.

Where sufficient historical data exists, the system should support comparisons between periods.

**Automated insights**

The platform should eventually generate written observations such as:

- Revenue increased or declined compared with the previous period.

- A particular outlet contributes the largest share of revenue.

- A product category is experiencing declining sales.

- Expenses increased faster than revenue.

- Customer purchases are becoming less frequent.

Insights must be derived from actual calculations and data. The system must not invent explanations or claim that a trend has a particular cause without supporting evidence.

**8. Dashboard and report management**

Users should be able to:

- View dashboards within their business workspace.

- Select reporting periods.

- Apply available filters.

- Explore detailed metrics.

- View previous reports.

- Generate updated reports after new data is uploaded.

- Export reports.

**Initial export formats**

- PDF management reports.

- Excel data or summary exports.

Report exports should include the business name, reporting period, generation date and relevant metric definitions.

**9. Business accounts and data security**

The platform must support multiple independent businesses.

Each business should have its own:

- Workspace.

- Users and permissions.

- Uploaded datasets.

- Reports.

- Reporting history.

- Settings.

A user belonging to one business must not be able to access another business's private data without explicit authorization.

Security requirements include:

- Secure authentication.

- Role-based access control.

- Secure file storage.

- Protected database access.

- Encryption in transit.

- Appropriate protection of stored data.

- Audit logs for important activities.

- Backup and recovery procedures.

The architecture should support tenant isolation from the beginning.

**10. Platform administration**

A platform administrator should be able to:

- View registered businesses.

- Manage user accounts.

- Activate or deactivate reporting modules.

- Monitor uploads and processing jobs.

- Review system errors.

- Manage subscription plans.

- Monitor platform usage.

This should be a separate administrative interface from the business user's workspace.

**11. MVP scope: What we should build first**

The first release should be a working restaurant reporting solution, not the entire long-term platform.

**Must have for MVP**

1.  User registration and login.

2.  Business workspace creation.

3.  Restaurant Intelligence module.

4.  Excel and CSV upload.

5.  Multiple related data tables.

6.  Data preview and validation.

7.  Basic field mapping.

8.  Restaurant-specific data processing.

9.  Automated restaurant dashboards.

10. Date and outlet filters.

11. Report export to PDF.

12. Saved datasets and report history.

13. Basic user roles and data isolation.

14. Platform administration.

**Later releases**

- Direct integrations with restaurant POS systems.

- Automatic scheduled data synchronization.

- More sophisticated automatic column recognition.

- AI-assisted data preparation.

- Advanced forecasting.

- Automated recommendations.

- Mobile application.

- Additional industry modules.

- Subscription billing and self-service plan upgrades.

These should be considered in the architecture but should not delay the first working release.

**12. Technical architecture considerations**

The developer should recommend the appropriate technology stack, but the system design should support the following principles.

**12. Acceptance criteria**

The restaurant MVP will be considered functionally ready when:

1.  A new user can register and create a business workspace.

2.  The user can upload a supported restaurant workbook.

3.  The system can identify and preview the relevant worksheets.

4.  The system can validate the uploaded data and report issues.

5.  The user can complete required field mappings.

6.  The system can process valid restaurant data.

7.  The restaurant dashboard displays correctly calculated metrics.

8.  Filters update the relevant dashboard results.

9.  The user can generate and download a PDF report.

10. The user can return to previously generated reports.

11. Separate businesses cannot access one another's data.

12. Processing errors are reported rather than silently ignored.
