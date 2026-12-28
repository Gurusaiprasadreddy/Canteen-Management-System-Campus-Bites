"""Sends OTP emails.

Uses the first provider that is configured:
  1. Brevo HTTPS API (BREVO_API_KEY)  - works on Render's free plan, which blocks SMTP
  2. SMTP (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD)
  3. Nothing configured: the OTP is printed in the backend terminal (development)
"""
import asyncio
import os
import smtplib
from email.message import EmailMessage

import httpx

from settings import env_value

SUBJECT = "Your Campus Bites verification code"


def _body(otp: str) -> str:
    return (
        f"Your Campus Bites verification code is {otp}.\n\n"
        "It expires in 10 minutes. If you did not request it, ignore this email."
    )


def _send_smtp(to: str, otp: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = SUBJECT
    msg["From"] = env_value("EMAIL_FROM") or env_value("SMTP_USER")
    msg["To"] = to
    msg.set_content(_body(otp))
    port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_class = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with smtp_class(env_value("SMTP_HOST"), port, timeout=15) as smtp:
        if port != 465:
            smtp.starttls()
        if env_value("SMTP_USER"):
            smtp.login(env_value("SMTP_USER"), env_value("SMTP_PASSWORD"))
        smtp.send_message(msg)


async def _send_brevo(to: str, otp: str) -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": env_value("BREVO_API_KEY")},
            json={
                "sender": {"name": "Campus Bites", "email": env_value("EMAIL_FROM")},
                "to": [{"email": to}],
                "subject": SUBJECT,
                "textContent": _body(otp),
            },
        )
        response.raise_for_status()


async def send_otp(to: str, otp: str) -> str:
    """Deliver the OTP and return how it was delivered: "email" or "terminal"."""
    if env_value("BREVO_API_KEY"):
        await _send_brevo(to, otp)
        return "email"
    if env_value("SMTP_HOST"):
        await asyncio.to_thread(_send_smtp, to, otp)
        return "email"
    print(f"\n{'=' * 50}\n  OTP for {to} is: {otp}\n{'=' * 50}\n", flush=True)
    return "terminal"
