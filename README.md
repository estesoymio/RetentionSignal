# Customer Retention Signal

A Streamlit prototype for cleaning monthly Excel exports, applying a sequential customer-retention funnel, ranking the final list, and previewing a test notification with a customer performance report link.

## Setup

Python and data files are required. This repository excludes customer data and credentials. Use an approved environment.

```powershell
py -m pip install -r requirements.txt
```

Create `source_files` and place the complete historical Excel exports there. Each workbook must contain an `Export` sheet and the expected 15-column schema in `refresh.py`. Run the cleaning pipeline before the first launch:

```powershell
py refresh.py
py -m streamlit run app.py
```

After setup, the dashboard accepts an Excel upload containing only new months and will validate, clean and refresh it. It rejects overlapping months and existing filenames. For revised year-to-date exports, replace the earlier source file using the same name. A refresh removes exact duplicates, then excludes rows without a Client Code; missing volume is preserved. Once a dashboard session is open it checks the source folder for changes. Keep previously imported files, replace revised year-to-date exports under the same filename, and check that the newest month is complete. The app does not ingest data from GitHub.

## Funnel and ranking

Customers pass through: at least 12 months since the last observed activity; revenue decline at the chosen threshold; then volume decline at the chosen threshold. Revenue and volume compare each customer's last active month with the immediately preceding calendar month. Missing comparisons do not pass. The final list contains only customers who pass all three stages.

Ranking is a provisional review priority, not a churn probability. Inactivity, revenue decline, volume decline and prior-month revenue percentile each contribute up to 25 points. See the app for the calculation and current thresholds. Explanations and customer outreach drafts use templates, not an AI model.

## Test email and report links

To enable test notifications, set the approved test recipient before starting the app:

```powershell
$env:RETENTION_TEST_EMAIL = 'your-test-address@example.com'
$env:RETENTION_DASHBOARD_URL = 'http://localhost:8501'
py -m streamlit run app.py
```

The test button sends only to that configured address using classic Outlook for Windows on the machine running Streamlit. It sends only when clicked. The report link uses the configured dashboard URL; localhost is accessible only on that machine. A report uses the current dataset up to the linked reporting month, not a frozen snapshot.

**The prototype has no authentication or per-customer authorization.** Keep it in a restricted environment. Appropriate access controls are required before a shared deployment. Never commit customer data, credentials, or internal links.
