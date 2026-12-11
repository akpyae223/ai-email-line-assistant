import os
import base64
from datetime import datetime
from collections import defaultdict
from typing import List, Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from pydantic import BaseModel, Field
from google import genai
from google.genai import types

# Gmail API imports
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# LINE Messaging API v3 imports
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    PushMessageRequest,
    TextMessage,
)


# ---------------------------------------------------------
# 1. Data Schemas (Pydantic) for Deterministic Extraction
# ---------------------------------------------------------
class InterviewDetail(BaseModel):
    is_interview_email: bool = Field(
        description="True if the email is about scheduling or confirming an interview appointment."
    )
    topic_group: str = Field(
        description=(
            "Normalized role category to group similar emails together. "
            "Examples: 'AI Engineer', 'Sales & Marketing'. "
            "Strip words like 'Trainee', 'Junior', or 'Senior' so similar roles group together."
        )
    )
    applicant_name: str = Field(
        description="Full name of the candidate/applicant from the subject or body. Use 'Not specified' if missing."
    )
    position: str = Field(
        description="Exact job title mentioned in the subject or body."
    )
    interview_datetime_iso: str = Field(
        description="Interview date and time in ISO 8601 format (YYYY-MM-DDTHH:MM:SS). Use 00:00:00 if time is not specified."
    )
    display_datetime: str = Field(
        description="Human-readable date and time, e.g., '30 Jul 2026, 10:00 AM', or date only if time is not specified."
    )


# ---------------------------------------------------------
# 2. Gmail Ingestion Module
# ---------------------------------------------------------
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


def get_gmail_service():
    """Authenticates and returns the Gmail API service."""
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
        creds = flow.run_local_server(port=0)
        with open("token.json", "w") as token:
            token.write(creds.to_json())
    return build("gmail", "v1", credentials=creds)


def _extract_body(payload: dict) -> str:
    """Recursively extracts plain-text body from Gmail message payload."""
    if "parts" in payload:
        for part in payload["parts"]:
            if part.get("mimeType") == "text/plain" and "data" in part.get("body", {}):
                return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="ignore")
            elif "parts" in part:
                text = _extract_body(part)
                if text:
                    return text
    elif "data" in payload.get("body", {}):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="ignore")
    return ""


def fetch_unread_emails(service, query: str = "is:unread subject:Interview") -> List[dict]:
    """Fetches unread emails matching the query."""
    results = service.users().messages().list(userId="me", q=query).execute()
    messages = results.get("messages", [])
    emails = []

    for msg in messages:
        msg_data = service.users().messages().get(userId="me", id=msg["id"], format="full").execute()
        headers = msg_data.get("payload", {}).get("headers", [])
        subject = next((h["value"] for h in headers if h["name"].lower() == "subject"), "(No Subject)")
        body = _extract_body(msg_data.get("payload", {}))
        emails.append({"id": msg["id"], "subject": subject, "body": body})

    return emails


def mark_email_as_read(service, msg_id: str):
    """Removes the UNREAD label from a processed Gmail message."""
    service.users().messages().modify(
        userId="me",
        id=msg_id,
        body={"removeLabelIds": ["UNREAD"]},
    ).execute()


# ---------------------------------------------------------
# 3. AI Extraction Module (Gemini Structured Outputs)
# ---------------------------------------------------------
def extract_interview_info(client: genai.Client, subject: str, body: str) -> Optional[InterviewDetail]:
    """Uses Gemini to extract normalized fields from an email."""
    prompt = f"""
    Analyze both the subject and body of the following email and extract the interview appointment details.
    Group similar job roles under a clean, normalized `topic_group` (e.g., 'AI Engineer' or 'Sales & Marketing').
    If applicant_name is not mentioned anywhere in the subject or body, set it to 'Not specified'.

    Email Subject: {subject}
    Email Body:
    {body}
    """

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=InterviewDetail,
            temperature=0.0,  # Zero temperature for deterministic extraction
        ),
    )

    detail = InterviewDetail.model_validate_json(response.text)
    if not detail.is_interview_email:
        return None
    if not detail.applicant_name.strip():
        detail.applicant_name = "Not specified"
    return detail


# ---------------------------------------------------------
# 4. Grouping & Chronological Sorting
# ---------------------------------------------------------
def _parse_sort_key(iso_str: str) -> datetime:
    try:
        return datetime.fromisoformat(iso_str)
    except ValueError:
        return datetime.max


def group_and_sort_interviews(details: List[InterviewDetail]) -> dict[str, List[InterviewDetail]]:
    """Groups interviews by topic_group and sorts chronologically (earliest to latest)."""
    grouped = defaultdict(list)
    for item in details:
        grouped[item.topic_group].append(item)

    for group_name in grouped:
        grouped[group_name].sort(key=lambda x: _parse_sort_key(x.interview_datetime_iso))

    return dict(grouped)


def format_summaries(grouped_data: dict[str, List[InterviewDetail]]) -> List[str]:
    """Formats each topic group into a separate, stakeholder-ready message."""
    messages = []
    for group_name, items in grouped_data.items():
        lines = [f"📋 Interview Schedule Summary: {group_name}", "=" * 32]
        for idx, item in enumerate(items, start=1):
            lines.append(
                f"{idx}. {item.display_datetime}\n"
                f"   • Applicant: {item.applicant_name}\n"
                f"   • Position: {item.position}"
            )
        messages.append("\n".join(lines))
    return messages


# ---------------------------------------------------------
# 5. LINE Notification Module
# ---------------------------------------------------------
def send_line_notifications(messages: List[str], recipient_id: str):
    """Sends each topic summary as a separate message via LINE Messaging API."""
    configuration = Configuration(access_token=os.environ["LINE_CHANNEL_ACCESS_TOKEN"])
    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        for msg_text in messages:
            push_request = PushMessageRequest(
                to=recipient_id,
                messages=[TextMessage(text=msg_text)],
            )
            line_bot_api.push_message(push_request)


# ---------------------------------------------------------
# 6. Main Pipeline Execution
# ---------------------------------------------------------
def run_pipeline(mock_emails: Optional[List[dict]] = None, mark_as_read: bool = False):
    gemini_client = genai.Client()
    gmail_service = None

    if mock_emails is not None:
        raw_emails = mock_emails
    else:
        gmail_service = get_gmail_service()
        raw_emails = fetch_unread_emails(gmail_service)

    extracted_items: List[InterviewDetail] = []
    for email in raw_emails:
        detail = extract_interview_info(gemini_client, email["subject"], email["body"])
        if detail:
            extracted_items.append(detail)
            if gmail_service and mark_as_read and email.get("id"):
                mark_email_as_read(gmail_service, email["id"])

    if not extracted_items:
        print("No interview emails found.")
        return

    grouped_interviews = group_and_sort_interviews(extracted_items)
    summary_messages = format_summaries(grouped_interviews)

    for msg in summary_messages:
        print(msg + "\n")

    line_target = os.getenv("LINE_STAKEHOLDER_USER_ID")
    if line_target and os.getenv("LINE_CHANNEL_ACCESS_TOKEN"):
        send_line_notifications(summary_messages, line_target)
        print("✅ Summaries sent to LINE stakeholders.")


if __name__ == "__main__":
    run_pipeline(mark_as_read=False)