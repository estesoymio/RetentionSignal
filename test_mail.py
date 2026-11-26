"""Send one explicitly requested test notification through classic Outlook for Windows."""
import sys
import os

TEST_RECIPIENT = os.environ.get('RETENTION_TEST_EMAIL', '').strip()


def send_test_notification(subject, body):
    if not TEST_RECIPIENT or '@' not in TEST_RECIPIENT or '\n' in TEST_RECIPIENT or '\r' in TEST_RECIPIENT:
        raise ValueError('Set RETENTION_TEST_EMAIL to the approved test recipient before starting the app.')
    if not subject.strip() or not body.strip():
        raise ValueError('The subject and message cannot be empty.')
    if sys.platform != 'win32':
        raise RuntimeError('Test email requires classic Outlook on the Windows computer running the dashboard.')
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise RuntimeError('Outlook support is missing. Install the updated requirements with py -m pip install -r requirements.txt.') from exc
    pythoncom.CoInitialize()
    try:
        outlook = win32com.client.Dispatch('Outlook.Application')
        mail = outlook.CreateItem(0)
        mail.To = TEST_RECIPIENT
        mail.Subject = subject
        mail.Body = body
        if not mail.Recipients.ResolveAll():
            raise RuntimeError('Outlook could not resolve the test recipient. Check Outlook account settings.')
        mail.Send()
    finally:
        pythoncom.CoUninitialize()
