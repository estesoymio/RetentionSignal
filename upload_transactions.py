"""Validate and add a new, non-overlapping monthly export, then rebuild the dashboard data."""
import os
from pathlib import Path
import tempfile
import pandas as pd
from openpyxl import load_workbook
from refresh import SOURCE, DATA, OUTPUT, COLUMNS, refresh


def upload_new_export(name, content):
    # Accept one new file only; never overwrite an existing historical workbook.
    if not name or name != Path(name).name or any(c in name for c in ('/', '\\', ':')) or name.startswith(('~$', '.')) or not name.lower().endswith('.xlsx'):
        raise ValueError('Choose a new .xlsx file with a normal filename.')
    SOURCE.mkdir(exist_ok=True)
    DATA.mkdir(exist_ok=True)
    target = SOURCE / name
    if target.exists():
        raise ValueError('A file with this name already exists. The upload will not overwrite it.')
    if not OUTPUT.exists():
        raise ValueError('The current cleaned dataset is missing. Restore it and the historical source files first.')
    if (DATA / '.refresh.lock').exists():
        raise ValueError('A refresh is already in progress. Try again when it finishes.')
    existing = pd.read_csv(OUTPUT, usecols=['Month - Year'])
    months = set(pd.to_datetime(existing['Month - Year'], errors='raise').dt.to_period('M').astype(str))
    temporary = None
    added = False
    try:
        with tempfile.NamedTemporaryFile(dir=SOURCE, prefix='.upload-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        workbook_stream = temporary.open('rb')
        try:
            wb = load_workbook(workbook_stream, read_only=True, data_only=True)
        except Exception:
            workbook_stream.close()
            raise
        try:
            if 'Export' not in wb.sheetnames:
                raise ValueError('The workbook must have an Export worksheet.')
            rows = wb['Export'].iter_rows(values_only=True)
            headers = next(rows, None)
            if not headers or list(headers[:len(COLUMNS)]) != COLUMNS or any(x is not None for x in headers[len(COLUMNS):]):
                raise ValueError('The workbook columns do not match the expected export schema.')
            new_months = set()
            count = 0
            for row in rows:
                if not any(v is not None for v in row): continue
                count += 1
                if any(v is not None for v in row[len(COLUMNS):]):
                    raise ValueError('Unexpected data appears outside the export columns.')
                value = row[0]
                if value is None or isinstance(value, (int, float)):
                    raise ValueError('Every source row must have a valid Month - Year date.')
                date = pd.to_datetime(value, errors='coerce')
                if pd.isna(date): raise ValueError('Every source row must have a valid Month - Year date.')
                new_months.add(str(date.to_period('M')))
            if not count: raise ValueError('The workbook has no transaction rows.')
            overlap = sorted(new_months & months)
            if overlap:
                raise ValueError('The upload overlaps existing month(s): ' + ', '.join(overlap) + '. Upload new months only; replace revised year-to-date exports using the documented source-file process.')
        finally:
            wb.close()
            workbook_stream.close()
        # Hard-link creation fails if another process created the target in the meantime.
        os.link(temporary, target)
        added = True
        message = refresh(force=True, stability_seconds=0)
        if not message.startswith('Refreshed'):
            raise RuntimeError(message)
        return message
    except Exception:
        if added: target.unlink(missing_ok=True)
        raise
    finally:
        if temporary: temporary.unlink(missing_ok=True)
