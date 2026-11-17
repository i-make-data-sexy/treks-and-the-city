# ========================================================================
#   About This File
# ========================================================================

"""
Sends an email over Gmail SMTP, with an App Password rather than the
account's real password (Gmail requires one once 2-Step Verification
is on). The only sender today is the search fallback's budget-cap
alert (see services/semantic_search.py), so this stays a single plain
function rather than a templated mailer. Never raises: a missing or
wrong credential should not break whatever feature tried to notify
someone, so a failure is logged and swallowed.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import logging
import smtplib
from email.message import EmailMessage



# ========================================================================
#   Sending
# ========================================================================

def send_email(
    host:     str,
    port:     int,
    username: str,
    password: str,
    to:       list,
    subject:  str,
    body:     str,
) -> bool:
    """
    Sends a plain-text email, logging rather than raising on failure

    Args:
        host (str): SMTP server (e.g. smtp.gmail.com)
        port (int): SMTP port (587 for STARTTLS)
        username (str): The sending Gmail address
        password (str): That address's App Password
        to (list): Recipient addresses
        subject (str): Email subject line
        body (str): Plain-text email body

    Returns:
        bool: True once the server accepted the message, False on any failure (missing credentials, a bad password, no network)
    """

    if not (username and password and to):
        logging.warning("send_email: missing SMTP credentials or recipient, skipped")
        return False

    message            = EmailMessage()
    message["From"]    = username
    message["To"]      = ", ".join(to)
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.starttls()
            server.login(username, password)
            server.send_message(message)
    except Exception:
        logging.exception("send_email: failed to send %r", subject)
        return False

    return True