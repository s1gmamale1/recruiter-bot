import os
import json
from datetime import datetime
import pytz
import gspread
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from dotenv import load_dotenv

load_dotenv()

TASHKENT = pytz.timezone("Asia/Tashkent")
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID")
SHEET_NAME = "Daily Reports"

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

HEADERS = [
    "Date", "Recruiter Name", "Telegram ID",
    "Leads AM", "Leads PM", "Total Leads",
    "Total Incoming Candidates", "Number of Submissions",
    "Driver Names", "DQP", "DQ from DQP", "Hire", "Submitted At",
]

TOKEN_PATH = "token.json"
CREDS_PATH = "credentials.json"


def _get_client():
    creds = None

    # On Railway: load token from environment variable
    token_json = os.getenv("GOOGLE_TOKEN_JSON")
    if token_json:
        creds = Credentials.from_authorized_user_info(json.loads(token_json), SCOPES)

    # Locally: load from token.json file
    elif os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

    # Refresh expired token
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        if not os.getenv("GOOGLE_TOKEN_JSON"):
            with open(TOKEN_PATH, "w") as f:
                f.write(creds.to_json())

    # First-time authorization (local only)
    if not creds or not creds.valid:
        if os.path.exists(CREDS_PATH):
            flow = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
            with open(TOKEN_PATH, "w") as f:
                f.write(creds.to_json())
        else:
            raise Exception("No credentials found. Run authorize.py locally first.")

    return gspread.authorize(creds)


def _get_sheet():
    client = _get_client()
    spreadsheet = client.open_by_key(SPREADSHEET_ID)
    try:
        sheet = spreadsheet.worksheet(SHEET_NAME)
    except gspread.WorksheetNotFound:
        sheet = spreadsheet.add_worksheet(title=SHEET_NAME, rows=1000, cols=20)
        sheet.append_row(HEADERS)
        sheet.format("A1:M1", {"textFormat": {"bold": True}})
    return sheet


def append_report_row(recruiter_name: str, user_id: int, data: dict):
    sheet = _get_sheet()
    submitted_at = datetime.now(TASHKENT).strftime("%Y-%m-%d %H:%M")
    today_str = datetime.now(TASHKENT).strftime("%m/%d/%Y")

    row = [
        data.get("date", ""), recruiter_name, str(user_id),
        data.get("leads_am", ""), data.get("leads_pm", ""),
        data.get("total_leads", ""), data.get("total_incoming", ""),
        data.get("submissions", ""), data.get("driver_names", ""),
        data.get("dqp", ""), data.get("dq", ""),
        data.get("hire", ""), submitted_at,
    ]

    # Update existing row if recruiter already submitted today
    all_rows = sheet.get_all_values()
    for i, r in enumerate(all_rows[1:], start=2):
        if len(r) >= 3 and r[0] == today_str and r[2] == str(user_id):
            sheet.update(f"A{i}:M{i}", [row])
            return

    sheet.append_row(row)


def get_submitted_today() -> list[str]:
    try:
        sheet = _get_sheet()
        today_str = datetime.now(TASHKENT).strftime("%m/%d/%Y")
        return [r[1] for r in sheet.get_all_values()[1:] if r and r[0] == today_str]
    except Exception:
        return []
