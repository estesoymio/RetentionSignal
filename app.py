from pathlib import Path
import pandas as pd
import streamlit as st
from core import build_customer_features, calculate_flags, rank_final_customers, customer_explanation, outreach_draft, notification
from refresh import refresh, MANIFEST
from test_mail import TEST_RECIPIENT, send_test_notification
from report_links import customer_report_link
from upload_transactions import upload_new_export
import os
import re
import json

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title='Retention Signal', layout='wide')

@st.cache_data
def load_customers():
    return pd.read_csv(ROOT / 'data/customer_risk_june_2026.csv', dtype={'Client Code': str})

@st.cache_data
def load_transactions():
    return pd.read_csv(ROOT / 'data/clean_transactions.csv.gz', dtype={'Client Code': str}, parse_dates=['Month - Year'])

@st.fragment(run_every=60)
def refresh_status():
    st.subheader('Data refresh')
    try:
        with st.spinner('Checking Excel source files...'):
            message = refresh()
        signature = (ROOT / 'data/clean_transactions.csv.gz').stat().st_mtime_ns
        previous = st.session_state.get('data_signature')
        st.session_state['data_signature'] = signature
        if message.startswith('Refreshed') or (previous is not None and previous != signature):
            st.cache_data.clear()
            st.rerun()
        if message == 'Up to date.' and MANIFEST.exists():
            report = json.loads(MANIFEST.read_text(encoding='utf-8'))
            st.success(f"Data refreshed through {report['latest_month'][:7]}")
            st.caption(f"{report['raw_rows']:,} raw rows; {report['exact_duplicates_removed']:,} exact duplicates and {report['missing_codes_removed_after_dedup']:,} missing-code rows removed.")
        else:
            st.info(message)
    except Exception as exc:
        st.error(f'Refresh failed: {exc}. Existing dashboard data was retained.')
    st.caption('Checks every 60 seconds while this dashboard session is open. Confirm the newest month is complete.')
with st.sidebar:
    refresh_status()

st.title('Customer Retention Signal')
st.caption('Rule-based prototype · Not a churn probability')
history = load_transactions()
months = sorted(history['Month - Year'].dt.to_period('M').dropna().unique(), reverse=True)

# A report link opens a focused customer view without depending on dashboard filters.
report_customer = st.query_params.get('report_customer')
if report_customer is not None:
    report_month_text = st.query_params.get('report_month', '')
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', report_month_text):
        st.error('The report link has an invalid reporting month.')
        st.stop()
    try:
        report_month = pd.Period(report_month_text, freq='M')
    except (ValueError, OverflowError):
        st.error('The report link has an invalid reporting month.')
        st.stop()
    if report_month not in months:
        st.error('The reporting month in this link is not available in the current dataset.')
        st.stop()
    customer_history = history.loc[history['Client Code'].eq(report_customer) & history['Month - Year'].dt.to_period('M').le(report_month)].copy()
    if customer_history.empty:
        st.error('The customer has no data in this dataset for the linked reporting month.')
        st.stop()
    customer_history = customer_history.sort_values('Month - Year', kind='stable')
    latest = customer_history.iloc[-1]
    customer_name = latest['Customer Name'] if pd.notna(latest['Customer Name']) else report_customer
    st.header(f'Customer performance: {customer_name}')
    st.caption(f'Client code: {report_customer} · Reporting month: {report_month.strftime("%B %Y")} · Last activity: {latest["Month - Year"].strftime("%B %Y")}')
    st.info('This report uses the current dataset through the reporting month in the link. Historical source updates can change the figures.')
    for col in ['Revenue USD', 'Volume USD']:
        customer_history[col] = pd.to_numeric(customer_history[col], errors='coerce')
    customer_history['volume_missing'] = customer_history['Volume USD'].isna().astype(int)
    grouped = customer_history.groupby('Month - Year')
    monthly = grouped[['Revenue USD', 'Volume USD']].sum(min_count=1).join(grouped['volume_missing'].sum().rename('Missing volume rows'))
    monthly['Volume USD'] = monthly['Volume USD'].where(monthly['Missing volume rows'].eq(0))
    st.markdown('**Monthly revenue (USD)**')
    st.line_chart(monthly[['Revenue USD']])
    st.markdown('**Monthly volume (USD)**')
    st.line_chart(monthly[['Volume USD']])
    st.caption('Months without source rows are omitted. Monthly volume is unavailable where any source volume value is missing.')
    st.dataframe(monthly.sort_index(ascending=False), use_container_width=True)
    with st.expander('Product-level monthly details'):
        product = customer_history.groupby(['Month - Year', 'Product'], dropna=False)[['Revenue USD', 'Volume USD']].sum(min_count=1).reset_index()
        st.caption('Product-level volume totals may be incomplete when source values are missing.')
        st.dataframe(product.sort_values('Month - Year', ascending=False), hide_index=True, use_container_width=True)
    st.stop()


if 'upload_result' in st.session_state:
    st.success(st.session_state.pop('upload_result'))
with st.expander('Upload new monthly transaction data'):
    st.write('Upload an Excel export containing new months only. The app validates the file, rebuilds the cleaned history, and updates the dashboard. Existing files are never overwritten.')
    st.caption('The file must use the same Export sheet and columns as the historical exports. Keep all historical source files in source_files. Revised year-to-date exports require the source-file process described in the README.')
    with st.form('transaction_upload', clear_on_submit=True):
        transaction_file = st.file_uploader('New transaction export (.xlsx)', type=['xlsx'])
        submit_upload = st.form_submit_button('Validate, clean and update dashboard')
    if submit_upload:
        if transaction_file is None:
            st.error('Select an Excel file first.')
        else:
            try:
                with st.spinner('Validating and rebuilding the historical dataset; this may take several minutes...'):
                    result = upload_new_export(transaction_file.name, transaction_file.getvalue())
                st.cache_data.clear()
                st.session_state['upload_result'] = result
                st.rerun()
            except Exception as exc:
                st.error(f'The file was not imported: {exc}')

with st.sidebar:
    st.header('Risk rules')
    as_of = st.selectbox('Reporting month', months, format_func=lambda x: x.strftime('%b %Y'))
    st.write('Activity: at least 12 months without a transaction row')
    revenue = st.slider('Revenue decline threshold (%)', 10, 90, 30, 5)
    volume = st.slider('Volume decline threshold (%)', 10, 90, 30, 5)
    st.caption('Compares each customer’s last active month with the calendar month immediately before it.')

@st.cache_data
def features_for_month(month):
    return build_customer_features(load_transactions(), str(month))

df = rank_final_customers(calculate_flags(features_for_month(as_of), revenue, volume))
st.caption(f'Reporting month: {as_of.strftime("%B %Y")} · Comparison periods vary by customer')
with st.sidebar:
    regions = sorted(df['Region'].dropna().astype(str).unique())
    chosen_regions = st.multiselect('Region', regions)
    owners = sorted(df['Account Manager'].dropna().astype(str).unique())
    owner = st.selectbox('Account manager', ['All', 'Unassigned'] + owners)
    query = st.text_input('Customer name or client code')
view = df.copy()
if chosen_regions: view = view[view['Region'].isin(chosen_regions)]
if owner == 'Unassigned': view = view[view['Account Manager'].isna()]
elif owner != 'All': view = view[view['Account Manager'].eq(owner)]
if query:
    match = view['Customer Name'].fillna('').str.contains(query, case=False, regex=False) | view['Client Code'].str.contains(query, case=False, regex=False)
    view = view[match]

cols = st.columns(4)
cols[0].metric('Customers in scope', f'{len(view):,}')
cols[1].metric('1. Inactive 12+ months', f"{view['Activity'].sum():,}")
cols[2].metric('2. Also revenue decline', f"{view['Revenue decline'].sum():,}")
cols[3].metric('3. Also volume decline', f"{view['Volume decline'].sum():,}")
revenue_unavailable = (view['Activity'] & view['revenue_change_pct'].isna()).sum()
volume_unavailable = (view['Revenue decline'] & view['volume_change_pct'].isna()).sum()
st.caption(f'{revenue_unavailable:,} activity customers have no usable revenue comparison; {volume_unavailable:,} revenue-flagged customers have no usable volume comparison.')
st.warning('Confirm reporting and historical source data are complete before interpreting inactivity. Manager assignments may be outdated.')
st.info('The final list contains only customers who meet all three conditions in order. Revenue and volume compare the last active month with the immediately preceding calendar month. Missing comparisons do not pass a stage.')
view = view.loc[view['Final list']].sort_values('priority_rank').copy()
st.subheader('Final list: all three signals')
st.caption('Priority ranks are calculated across the complete final list before filters. Higher scores indicate higher review priority, not a churn probability.')
with st.expander('How priority is calculated'):
    st.write('Four factors contribute up to 25 points each: months inactive, capped at 24; revenue decline, capped at 100%; volume decline, capped at 100%; and prior-month revenue percentile within the full final list. Ties are ordered by client code. The score is provisional.')
show=['priority_rank','priority_score','Client Code','Customer Name','Account Manager','Region','last_month','prior_month','months_since_activity','prior_revenue','recent_revenue','revenue_change_pct','prior_volume','recent_volume','volume_change_pct']
st.dataframe(view[show], hide_index=True, use_container_width=True)
st.download_button('Download final customer list', view.to_csv(index=False).encode('utf-8'), 'final_at_risk_customers.csv', 'text/csv')

st.subheader('Customer detail')
if view.empty:
    st.write('No customers in the final list match these filters.')
    st.stop()
options = view['Client Code'].tolist()
names = view.set_index('Client Code')['Customer Name'].fillna('Unnamed customer').to_dict()
selected = st.selectbox('Select a customer', options, format_func=lambda x: f'{names.get(x)} ({x})')
row = view.loc[view['Client Code'].eq(selected)].iloc[0]
st.markdown('**Explanation**')
st.write(customer_explanation(row))
st.caption(f"Priority rank {int(row['priority_rank']):,} · Score {row['priority_score']:.1f} / 100. The score combines inactivity, both declines, and prior revenue.")
st.markdown('**Customer outreach draft — review before sending**')
st.text_area('Outreach draft', outreach_draft(row), height=240)
st.caption('This is a template based on the calculated customer data. Review and personalize it before sending; the app does not send it.')
st.caption('The account manager is from one latest-month source row; verify ownership and contact details before sending.')
history = history.loc[history['Client Code'].eq(selected) & history['Month - Year'].dt.to_period('M').le(as_of)].copy()
history['Revenue USD'] = pd.to_numeric(history['Revenue USD'], errors='coerce')
history['Volume USD'] = pd.to_numeric(history['Volume USD'], errors='coerce')
history['volume_missing'] = history['Volume USD'].isna().astype(int)
g=history.groupby('Month - Year')
trend=g[['Revenue USD','Volume USD']].sum(min_count=1).join(g['volume_missing'].sum().rename('Missing volume rows'))
st.markdown('**Monthly revenue (USD)**')
st.line_chart(trend[['Revenue USD']])
st.markdown('**Monthly volume (USD)**')
st.line_chart(trend[['Volume USD']])
st.caption('Months with no source rows are omitted. Volume totals may be incomplete when source values are missing; see the table.')
st.dataframe(trend.sort_index(ascending=False), use_container_width=True)
with st.expander('Product-level monthly details'):
    grouped=history.groupby(['Month - Year','Product'], dropna=False)[['Revenue USD','Volume USD']].sum(min_count=1).reset_index()
    st.dataframe(grouped.sort_values('Month - Year',ascending=False), hide_index=True, use_container_width=True)
st.subheader('Test notification to yourself')
st.caption('Preview the internal account-manager notification below. Send a test only to your configured Corpay address using classic Outlook on the computer running this dashboard.')
full_notification = notification(row)
subject_line, _, notification_body = full_notification.partition('\n\n')
subject = '[TEST] ' + subject_line.removeprefix('Subject: ')
base_url = st.text_input('Dashboard address for report links', value=os.environ.get('RETENTION_DASHBOARD_URL', 'http://localhost:8501'), help='Use the shared dashboard address for sales reps. localhost works only on the dashboard computer.')
try:
    report_link = customer_report_link(base_url, selected, as_of)
    notification_body += '\n\nCustomer performance report: ' + report_link
    if base_url.lower().startswith(('http://localhost', 'http://127.0.0.1', 'http://[::1]')):
        st.warning('This localhost link works only on the dashboard computer. Use an accessible shared dashboard address for other recipients.')
except ValueError as exc:
    report_link = None
    st.error(f'Report link: {exc}')
st.text_input('Test recipient', value=TEST_RECIPIENT or 'Set RETENTION_TEST_EMAIL before starting the app', disabled=True)
st.text_input('Email subject', value=subject, disabled=True)
st.text_area('Email preview', value=notification_body, height=280, disabled=True)
if st.button('Send test email via Outlook', key=f'send_test_{selected}', disabled=report_link is None or not TEST_RECIPIENT):
    try:
        send_test_notification(subject, notification_body)
        st.success('Outlook accepted the test message for sending. Check your inbox or Outlook Sent Items to confirm delivery.')
    except Exception as exc:
        st.error(f'The test message could not be sent: {exc}')
st.caption('Only the selected customer is included. No automatic notifications are sent.')
