"""Refresh the clean transaction file from a complete folder of Excel exports."""
import json
import os
from pathlib import Path
import tempfile
import time
import pandas as pd
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'source_files'
DATA = ROOT / 'data'
OUTPUT = DATA / 'clean_transactions.csv.gz'
MANIFEST = DATA / 'refresh_manifest.json'
COLUMNS = ['Month - Year', 'Customer Category', 'Region', 'Account Executive', 'Account Manager', 'Trader', 'Account Status', 'Verticals', 'Product', 'Industry', 'Last Trade Date', 'Revenue USD', 'Volume USD', 'Client Code', 'Customer Name']


def inventory():
    files = sorted(p for p in SOURCE.glob('*.xlsx') if not p.name.startswith('~$'))
    return {p.name: {'size': p.stat().st_size, 'mtime_ns': p.stat().st_mtime_ns} for p in files}


def refresh(force=False, stability_seconds=60):
    SOURCE.mkdir(exist_ok=True)
    DATA.mkdir(exist_ok=True)
    before = inventory()
    if not before:
        return 'No Excel files in source_files; using the existing clean data.'
    old = json.loads(MANIFEST.read_text(encoding='utf-8')) if MANIFEST.exists() else None
    if old and old['files'] == before and OUTPUT.exists() and not force:
        return 'Up to date.'
    if old and not set(old['files']).issubset(before):
        raise ValueError('Previously imported source files are missing. Restore them before refreshing.')
    if any(time.time() - (v['mtime_ns'] / 1e9) < stability_seconds for v in before.values()):
        return 'Waiting for source files to finish copying before refresh.'
    lock = DATA / '.refresh.lock'
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return 'Another refresh is in progress. If no refresh is running, remove data/.refresh.lock.'
    os.close(fd)
    temp = None
    try:
        frames = []
        for name in before:
            wb = load_workbook(SOURCE / name, read_only=True, data_only=True)
            try:
                if 'Export' not in wb.sheetnames:
                    raise ValueError(f'{name}: required Export worksheet is missing.')
                rows = wb['Export'].iter_rows(values_only=True)
                headers = next(rows, None)
                if headers is None or list(headers[:len(COLUMNS)]) != COLUMNS or any(x is not None for x in headers[len(COLUMNS):]):
                    raise ValueError(f'{name}: column headers differ from the expected export schema.')
                values = []
                for row in rows:
                    if any(v is not None for v in row):
                        if any(v is not None for v in row[len(COLUMNS):]):
                            raise ValueError(f'{name}: unexpected data outside the export columns.')
                        values.append(tuple(None if isinstance(v, str) and v in ('#N/A', '#VALUE!', '#REF!', '#DIV/0!', '#NAME?', '#NUM!', '#NULL!') else v for v in row[:len(COLUMNS)]))
                frames.append(pd.DataFrame(values, columns=COLUMNS))
            finally:
                wb.close()
        raw = pd.concat(frames, ignore_index=True)
        raw_count = len(raw)
        dedup = raw.drop_duplicates()
        duplicates = raw_count - len(dedup)
        codes = dedup['Client Code'].astype('string').str.strip()
        missing_code = codes.isna() | codes.eq('')
        missing_count = int(missing_code.sum())
        clean = dedup.loc[~missing_code].copy()
        if clean.empty:
            raise ValueError('No valid Client Codes remain after cleaning.')
        clean['Client Code'] = codes.loc[~missing_code]
        # Reject unparseable nonempty values rather than silently treating them as missing.
        for col in ['Month - Year', 'Last Trade Date']:
            parsed = pd.to_datetime(clean[col], errors='coerce')
            invalid = clean[col].notna() & parsed.isna()
            if invalid.any(): raise ValueError(f'{col}: {int(invalid.sum())} invalid dates.')
            clean[col] = parsed
        if clean['Month - Year'].isna().any(): raise ValueError('Month - Year has missing dates.')
        for col in ['Revenue USD', 'Volume USD']:
            parsed = pd.to_numeric(clean[col], errors='coerce')
            if (clean[col].notna() & parsed.isna()).any(): raise ValueError(f'{col}: invalid numeric values.')
            clean[col] = parsed
        clean['volume_missing'] = clean['Volume USD'].isna().astype(int)
        if inventory() != before: raise ValueError('Source files changed during reading; retry after copying finishes.')
        # Do not silently drop existing historical customers or months.
        if OUTPUT.exists():
            existing = pd.read_csv(OUTPUT, usecols=['Client Code', 'Month - Year'], dtype={'Client Code': str})
            existing_codes = set(existing['Client Code'].dropna())
            existing_months = set(pd.to_datetime(existing['Month - Year']).dt.to_period('M').astype(str))
            new_months = set(clean['Month - Year'].dt.to_period('M').astype(str))
            if not existing_codes.issubset(set(clean['Client Code'])) or not existing_months.issubset(new_months):
                raise ValueError('Source folder does not cover all existing customer codes and months. Include the complete historical exports.')
        summary = {'files': before, 'raw_rows': raw_count, 'exact_duplicates_removed': duplicates, 'missing_codes_removed_after_dedup': missing_count, 'clean_rows': len(clean), 'customers': int(clean['Client Code'].nunique()), 'earliest_month': str(clean['Month - Year'].min().date()), 'latest_month': str(clean['Month - Year'].max().date())}
        with tempfile.NamedTemporaryFile(dir=DATA, suffix='.csv.gz', delete=False) as f: temp = Path(f.name)
        clean.to_csv(temp, index=False, compression='gzip')
        os.replace(temp, OUTPUT)
        temp = None
        manifest_temp = DATA / '.refresh_manifest.tmp'
        manifest_temp.write_text(json.dumps(summary, indent=2), encoding='utf-8')
        os.replace(manifest_temp, MANIFEST)
        return f"Refreshed {len(clean):,} rows and {summary['customers']:,} customers through {summary['latest_month'][:7]}. Check that the latest month is complete."
    finally:
        if temp and temp.exists(): temp.unlink()
        lock.unlink(missing_ok=True)

if __name__ == '__main__':
    print(refresh(force=True, stability_seconds=0))
