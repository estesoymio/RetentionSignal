import numpy as np
import pandas as pd


def build_customer_features(transactions, as_of):
    """Build rolling three-month comparisons from cleaned transaction rows."""
    data = transactions.copy()
    data['Month - Year'] = pd.to_datetime(data['Month - Year']).dt.to_period('M').dt.to_timestamp()
    end = pd.Timestamp(as_of).to_period('M').to_timestamp()
    data = data.loc[data['Month - Year'].le(end)].copy()
    if data.empty:
        raise ValueError('No transactions exist on or before the selected month.')
    for col in ['Revenue USD', 'Volume USD']:
        data[col] = pd.to_numeric(data[col], errors='coerce')
    data = data.sort_values('Month - Year', kind='stable')
    keys = 'Client Code'
    first = data.groupby(keys)['Month - Year'].min().rename('first_month')
    last = data.groupby(keys)['Month - Year'].max().rename('last_month')
    attrs = ['Customer Name', 'Account Manager', 'Region', 'Industry', 'Customer Category']
    result = data.drop_duplicates(keys, keep='last').set_index(keys)[attrs].join(first).join(last)
    result['months_since_activity'] = (end.year - result['last_month'].dt.year) * 12 + end.month - result['last_month'].dt.month
    # Aggregate each customer-month once, then compare the last observed month
    # with the immediately preceding calendar month (not the previous active month).
    data['_missing_volume'] = data['Volume USD'].isna().astype(int)
    grouped = data.groupby([keys, 'Month - Year'])
    monthly = grouped[['Revenue USD', 'Volume USD']].sum(min_count=1)
    monthly['missing_volume'] = grouped['_missing_volume'].sum()
    monthly = monthly.reset_index()
    last_dates = result[['last_month']].reset_index()
    last_dates['prior_month'] = last_dates['last_month'] - pd.DateOffset(months=1)
    for label, date_col in [('recent', 'last_month'), ('prior', 'prior_month')]:
        lookup = last_dates[[keys, date_col]].merge(monthly, left_on=[keys, date_col], right_on=[keys, 'Month - Year'], how='left').set_index(keys)
        result[label + '_revenue'] = lookup['Revenue USD']
        result[label + '_volume'] = lookup['Volume USD']
        result[label + '_missing_volume_rows'] = lookup['missing_volume']
    result['prior_month'] = result['last_month'] - pd.DateOffset(months=1)
    for measure in ['revenue', 'volume']:
        prior = result['prior_' + measure]
        recent = result['recent_' + measure]
        eligible = prior.ge(0.005) & recent.notna()
        if measure == 'volume':
            eligible &= result['prior_missing_volume_rows'].eq(0) & result['recent_missing_volume_rows'].eq(0)
        result[measure + '_change_pct'] = ((recent - prior) / prior * 100).where(eligible)
    result['as_of'] = end
    result['comparison_periods'] = result['prior_month'].dt.strftime('%b %Y') + ' to ' + result['last_month'].dt.strftime('%b %Y')
    return result.reset_index()

def calculate_flags(df, revenue_drop=30, volume_drop=30):
    out = df.copy()
    out['Activity'] = pd.to_numeric(out['months_since_activity'], errors='coerce').ge(12)
    out['Revenue decline'] = out['Activity'] & pd.to_numeric(out['revenue_change_pct'], errors='coerce').le(-revenue_drop)
    out['Volume decline'] = out['Revenue decline'] & pd.to_numeric(out['volume_change_pct'], errors='coerce').le(-volume_drop)
    out['Final list'] = out['Volume decline']
    return out

def rank_final_customers(df):
    """Rank the complete final cohort before filters; higher scores mean higher priority."""
    out = df.copy()
    final = out.loc[out['Final list']].copy()
    out['priority_score'] = float('nan')
    out['priority_rank'] = pd.Series(pd.NA, index=out.index, dtype='Int64')
    if final.empty:
        return out
    inactivity = pd.to_numeric(final['months_since_activity']).clip(lower=0, upper=24) / 24
    revenue_decline = (-pd.to_numeric(final['revenue_change_pct'])).clip(lower=0, upper=100) / 100
    volume_decline = (-pd.to_numeric(final['volume_change_pct'])).clip(lower=0, upper=100) / 100
    # Percentile is relative to the full final cohort, including ties.
    prior_revenue = pd.to_numeric(final['prior_revenue']).rank(pct=True, method='average')
    final['priority_score'] = 25 * (inactivity + revenue_decline + volume_decline + prior_revenue)
    final = final.sort_values(['priority_score', 'Client Code'], ascending=[False, True], kind='stable')
    out.loc[final.index, 'priority_score'] = final['priority_score']
    out.loc[final.index, 'priority_rank'] = range(1, len(final) + 1)
    return out


def outreach_draft(row):
    name = row.get('Customer Name')
    name = str(name).strip() if pd.notna(name) and str(name).strip() else str(row['Client Code'])
    last = pd.Timestamp(row['last_month']).strftime('%B %Y')
    return (f"Subject: Checking in with {name}\n\n"
            f"Hi [customer contact],\n\n"
            f"I hope you are well. I wanted to check in on {name}'s current needs. "
            f"Our records show the most recent transaction activity in {last}, and I would welcome "
            "the opportunity to understand whether your needs or priorities have changed.\n\n"
            "Would you be available for a brief conversation in the coming weeks?\n\n"
            "Best,\n[Your name]")


def customer_explanation(row):
    prior = pd.Timestamp(row['prior_month']).strftime('%B %Y')
    recent = pd.Timestamp(row['last_month']).strftime('%B %Y')
    return (f"As of {pd.Timestamp(row['as_of']).strftime('%B %Y')}, the last observed transaction "
            f"was in {recent}, {int(row['months_since_activity'])} calendar months earlier. "
            f"From {prior} to {recent}, revenue changed from ${row['prior_revenue']:,.2f} to "
            f"${row['recent_revenue']:,.2f} ({row['revenue_change_pct']:.1f}%), and volume changed from "
            f"${row['prior_volume']:,.2f} to ${row['recent_volume']:,.2f} "
            f"({row['volume_change_pct']:.1f}%). These are observed changes; the data does not establish their cause.")

def explain(row):
    reasons = []
    if row['Activity']:
        reasons.append(f"No source transaction row for {int(row['months_since_activity'])} month(s); last observed month: {str(row['last_month'])[:7]}.")
    if row['Revenue decline']:
        reasons.append(f"Revenue changed {row['revenue_change_pct']:.1f}% for {row.get('comparison_periods', 'the comparison periods')}.")
    if row['Volume decline']:
        reasons.append(f"Volume changed {row['volume_change_pct']:.1f}% for {row.get('comparison_periods', 'the comparison periods')}.")
    if not reasons:
        reasons.append('No rule was triggered; missing comparisons can limit this assessment.')
    return reasons

def notification(row):
    name = row.get('Customer Name')
    name = str(name) if pd.notna(name) else str(row['Client Code'])
    manager = row.get('Account Manager')
    owner = str(manager) if pd.notna(manager) else 'Unassigned — verify account owner'
    return (f"Subject: Retention review — {name}\n\n"
            f"Customer: {name} ({row['Client Code']})\nAccount manager: {owner}\n"
            f"Sequential funnel: Activity → Revenue decline → Volume decline\nAs of: {pd.Timestamp(row['as_of']).strftime('%B %Y')}\n\n"
            "Signals:\n" + '\n'.join('- ' + x for x in explain(row)) +
            "\n\nSuggested action: Review recent customer activity and contact the customer if appropriate.\n"
            "This is a rule-based signal for review; it does not establish why activity changed.")
