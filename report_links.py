"""Create links to a customer report in this Streamlit app."""
from urllib.parse import urlencode, urlsplit, urlunsplit


def customer_report_link(base_url, client_code, month):
    parts = urlsplit(base_url.strip())
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('Enter a dashboard URL beginning with http:// or https://, without credentials.')
    if parts.query or parts.fragment or any(c.isspace() for c in parts.netloc):
        raise ValueError('Use the dashboard base URL without a query string or fragment.')
    # Accessing port validates its syntax and range.
    try:
        parts.port
    except ValueError as exc:
        raise ValueError('The dashboard URL has an invalid port.') from exc
    query = urlencode({'report_customer': str(client_code), 'report_month': str(month)})
    return urlunsplit((parts.scheme, parts.netloc, parts.path or '/', query, ''))
