from azure.communication.email import EmailClient
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import jwt
from jinja2 import Template
from jwt.exceptions import InvalidTokenError

from app.core.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class EmailData:
    html_content: str
    subject: str


def render_email_template(*, template_name: str, context: dict[str, Any]) -> str:
    template_str = (
        Path(__file__).parent / "email-templates" / "build" / template_name
    ).read_text()
    html_content = Template(template_str).render(context)
    return html_content


async def send_email_with_acs(
    *,
    email_to: str,
    subject: str = "",
    html_content: str = "",
) -> None:
    assert settings.emails_enabled, "no provided configuration for email variables"

    client = EmailClient.from_connection_string(settings.ACS_CONNECTION_STRING)

    try:
        sender = settings.ACS_SENDER_EMAIL
        recipients = {"to": [{"address": email_to}]}
        content_type = "html" 
        email_message = {
            "senderAddress": sender,
            "content": {
                "subject": subject,
                content_type: html_content,
            },
            "recipients": recipients,
        }
        
        response = client.begin_send(email_message).result()
        logger.info(f"Email sent successfully: {response}")
    except Exception as e:
        logger.error(f"Error sending email via ACS: {e}")
        raise


async def generate_test_email(email_to: str) -> EmailData:
    project_name = settings.PROJECT_NAME
    subject = f"{project_name} - Test email"
    html_content = render_email_template(
        template_name="test_email.html",
        context={"project_name": settings.PROJECT_NAME, "email": email_to},
    )
    return EmailData(html_content=html_content, subject=subject)


async def send_email(*, email_to: str, subject: str = "", html_content: str = "") -> None:
    """
    This wrapper ensures compatibility with the existing structure while
    delegating the actual sending logic to ACS.
    """
    await send_email_with_acs(email_to=email_to, subject=subject, html_content=html_content)
