# AI Email-to-LINE Interview Assistant

An automated Python assistant that monitors unread interview appointment emails in Gmail, extracts structured appointment metadata using Gemini (`gemini-3.5-flash-lite`) with Pydantic schemas, groups similar roles chronologically, and sends formatted schedule summaries to stakeholders via the LINE Messaging API v3.

## Architecture & Key Design Choices

1. **Gmail Ingestion (`gmail.modify`)**: Queries Gmail for matching unread messages (default: `is:unread subject:Interview`), decodes plain-text message bodies, and optionally removes the `UNREAD` label after processing.
2. **Structured LLM Extraction**: Uses `google-genai` with `response_schema=InterviewDetail` and `temperature=0.0` to extract `is_interview_email`, normalized `topic_group` (e.g., grouping *AI Engineer* and *AI Engineer Trainee* under `AI Engineer`), `applicant_name`, `position`, `interview_datetime_iso`, and `display_datetime`.
3. **Deterministic Grouping & Sorting**: Groups extracted items by `topic_group` and sorts each group chronologically in Python using ISO 8601 timestamps rather than relying on the LLM to order records.
4. **LINE Messaging API v3 Delivery**: Formats each role group into a readable schedule summary and pushes it as a text message using `MessagingApi.push_message`.

## Tech Stack

- **Runtime**: Python 3.12
- **AI & Schema Validation**: `google-genai`, `pydantic`
- **Email Integration**: Gmail API (`google-api-python-client`, `google-auth-oauthlib`, `google-auth`)
- **Messaging**: LINE Messaging API v3 (`line-bot-sdk`)

## Setup

### 1. Install Dependencies

```bash
pip install google-genai pydantic google-api-python-client google-auth-oauthlib line-bot-sdk python-dotenv
```

### 2. Configure Gmail OAuth Credentials

1. Download your OAuth client credentials from Google Cloud Console and save them as `credentials.json` in the project root.
2. On the first live run, a browser window will prompt you to authorize Gmail access and create `token.json` locally.

### 3. Set Environment Variables

Set the following environment variables (or place them in a local `.env` file):

```powershell
$env:GEMINI_API_KEY="your_gemini_api_key"
$env:LINE_CHANNEL_ACCESS_TOKEN="your_line_channel_access_token"
$env:LINE_STAKEHOLDER_USER_ID="your_line_recipient_user_or_group_id"
```

## Running the Assistant

```powershell
python email_to_line_assistant.py
```

To automatically mark processed emails as read so they are not re-sent on future runs, pass `mark_as_read=True` to `run_pipeline(mark_as_read=True)` in `email_to_line_assistant.py`.

## Project Structure

```text
├── email_to_line_assistant.py
├── README.md
├── .gitignore
├── credentials.json   # Local only (gitignored)
├── token.json         # Generated after OAuth login (gitignored)
└── .env               # Local secrets (gitignored)
```
