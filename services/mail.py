# ========================================================================
#   About This File
# ========================================================================

"""
Sends an email over the same SMTP relay Cloud Kingdom and Safe Models
already use (smtp-relay.gmail.com, Google Workspace's relay for
support@annielytics.com, authenticated with an App Password rather
than the account's real password). The IPv4 lookup, local_hostname,
and double ehlo() exist because that pairing is what those two apps'
own mailer code already found works against this relay. The only
sender today is the search fallback's budget-cap alert (see
services/semantic_search.py), so this stays a single plain function
rather than a templated mailer. Never raises: a missing or wrong
credential should not break whatever feature tried to notify someone,
so a failure is logged and swallowed.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import logging
import smtplib
import socket
from email.mime.multipart import MIMEMultipart
from email.mime.text      import MIMEText



# ========================================================================
#   Sending
# ========================================================================

def send_email(
    host:       str,
    port:       int,
    user:       str,
    password:   str,
    from_email: str,
    from_name:  str,
    to:         list,
    subject:    str,
    body:       str,
) -> bool:
    """
    Sends a plain-text email, logging rather than raising on failure

    Args:
        host (str): SMTP relay (smtp-relay.gmail.com)
        port (int): SMTP port (587 for STARTTLS)
        user (str): The relay account's login (the real SMTP_USER, which may differ from from_email)
        password (str): That account's App Password
        from_email (str): The address the email appears to come from
        from_name (str): The display name paired with from_email
        to (list): Recipient addresses
        subject (str): Email subject line
        body (str): Plain-text email body

    Returns:
        bool: True once the relay accepted the message, False on any failure (SMTP_HOST unset, a bad password, no network)
    """

    if not (host and to):
        logging.warning("send_email: SMTP_HOST or recipient missing, skipped")
        return False

    message            = MIMEMultipart()
    message["From"]    = f"{from_name} <{from_email}>"
    message["To"]      = ", ".join(to)
    message["Subject"] = subject
    message.attach(MIMEText(body, "plain"))

    try:
        ipv4_host = socket.gethostbyname(host)
        with smtplib.SMTP(ipv4_host, port, timeout=15,
                          local_hostname="annielytics.com") as server:
            server.ehlo("annielytics.com")
            server.starttls()
            server.ehlo("annielytics.com")
            if user and password:
                server.login(user, password)
            server.send_message(message, to_addrs=to)
    except Exception:
        logging.exception("send_email: failed to send %r", subject)
        return False

    return True