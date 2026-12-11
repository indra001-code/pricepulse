import os
import smtplib
from email.message import EmailMessage

from backend.database.notifications import create_notification, has_duplicate_notification
from backend.database.users import get_user_settings


def get_smtp_status():
    """Check whether SMTP credentials are configured in environment variables."""
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    port = int(os.getenv("SMTP_PORT", "465"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()

    configured = bool(
        host
        and user
        and password
        and "your_email" not in user
        and "your_app_password" not in password
    )
    return {
        "configured": configured,
        "host": host,
        "port": port,
        "user": user if configured else "",
    }


def send_price_alert_email(to_email, product_name, store, current_price, target_price):
    """Send an SMTP email notification when a product reaches its target price."""
    smtp_cfg = get_smtp_status()
    if not to_email:
        return False, "No recipient email configured."
    if not smtp_cfg["configured"]:
        return False, "SMTP credentials not configured in .env (in-app alert logged)."

    savings = max(0.0, float(target_price) - float(current_price))
    msg = EmailMessage()
    msg["Subject"] = f"Price Drop Alert: {product_name}"
    msg["From"] = smtp_cfg["user"]
    msg["To"] = to_email
    msg.set_content(
        f"Smart Price Tracker Alert\n\n"
        f"Product       : {product_name}\n"
        f"Store         : {store}\n"
        f"Current Price : ₹{float(current_price):,.2f}\n"
        f"Target Price  : ₹{float(target_price):,.2f}\n"
        f"You Save      : ₹{savings:,.2f}\n"
    )

    try:
        with smtplib.SMTP_SSL(smtp_cfg["host"], smtp_cfg["port"], timeout=10) as smtp:
            smtp.login(smtp_cfg["user"], os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
        return True, f"Email alert sent to {to_email}."
    except Exception as err:
        return False, f"Email failed: {err}"


def send_test_email(to_email):
    """Send a test email to verify SMTP credentials."""
    smtp_cfg = get_smtp_status()
    if not to_email or "@" not in to_email:
        return False, "Enter a valid recipient email address."
    if not smtp_cfg["configured"]:
        return False, "Configure SMTP_HOST, SMTP_PORT, SMTP_USER, and SMTP_PASSWORD in .env first."

    msg = EmailMessage()
    msg["Subject"] = "Smart Price Tracker — Test Email Notification"
    msg["From"] = smtp_cfg["user"]
    msg["To"] = to_email
    msg.set_content(
        "Your Smart Price Tracker SMTP email alerts are configured and working properly."
    )

    try:
        with smtplib.SMTP_SSL(smtp_cfg["host"], smtp_cfg["port"], timeout=10) as smtp:
            smtp.login(smtp_cfg["user"], os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
        return True, f"Test email sent successfully to {to_email}."
    except Exception as err:
        return False, f"SMTP test failed: {err}"


def trigger_target_alert_if_needed(db, product_name, store, current_price, target_price):
    """Evaluate target price, prevent duplicates, log notification, and optionally email user."""
    if current_price is None or target_price is None or float(target_price) <= 0:
        return {"triggered": False, "duplicate": False, "message": "No target set."}

    curr = float(current_price)
    target = float(target_price)
    if curr > target:
        return {
            "triggered": False,
            "duplicate": False,
            "message": f"Current price ₹{curr:,.2f} is ₹{curr - target:,.2f} above target.",
        }

    if has_duplicate_notification(db, product_name, store, curr, target):
        return {
            "triggered": True,
            "duplicate": True,
            "message": "Target reached (duplicate notification skipped for unchanged price).",
        }

    settings = get_user_settings(db)
    recipient = settings.get("email", "")
    alerts_enabled = settings.get("alerts_enabled", True)

    email_sent = False
    status_msg = "In-app target price alert recorded."
    if alerts_enabled and recipient:
        email_sent, status_msg = send_price_alert_email(
            recipient, product_name, store, curr, target
        )

    create_notification(
        db=db,
        product_name=product_name,
        store=store,
        triggered_price=curr,
        target_price=target,
        recipient_email=recipient,
        email_sent=email_sent,
        status_message=status_msg,
    )

    return {
        "triggered": True,
        "duplicate": False,
        "email_sent": email_sent,
        "message": f"Target reached! {status_msg}",
    }
