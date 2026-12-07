import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import gspread
import pandas as pd
from dotenv import load_dotenv
from gspread.utils import ValueRenderOption
from src.chatbot.date_utils import normalize_tracker_date
from src.chatbot.llm.tools import upsert_job_application

load_dotenv(ROOT / ".env")

parser = argparse.ArgumentParser(
    description="Import Google Sheets job applications for a chatbot username."
)
parser.add_argument(
    "--user-id",
    required=True,
    help="Username that should own the imported applications.",
)
USER_ID = parser.parse_args().user_id.strip()
if not USER_ID:
    parser.error("--user-id must not be empty.")

SPREADSHEET_ID = "1AcESK2X4c800Ycya4gThRPodfKW3M-cT3lgjO3f6MN4"
credentials_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
if not credentials_path:
    raise RuntimeError(
        "Set GOOGLE_APPLICATION_CREDENTIALS to your Google service-account JSON file."
    )

worksheet = gspread.service_account(filename=credentials_path).open_by_key(
    SPREADSHEET_ID
).worksheet("Applications")
df = pd.DataFrame.from_records(
    worksheet.get_all_records(
        head=4, value_render_option=ValueRenderOption.unformatted
    )
)
required_columns = {
    "Company",
    "Role",
    "Status",
    "Role Track",
    "Source",
    "Date Applied",
    "Contact / Referral",
    "Follow-up Date",
    "Job Link",
    "Notes",
}
missing_columns = sorted(required_columns.difference(df.columns))
if missing_columns:
    raise ValueError(
        f"Google Sheet is missing expected columns: {', '.join(missing_columns)}"
    )

df = df[df["Company"].notna() & df["Role"].notna()].copy()

imported = 0

for _, row in df.iterrows():
    company = str(row["Company"]).strip()
    role = str(row["Role"]).strip()
    status = str(row["Status"]).strip() if pd.notna(row["Status"]) else "Applied"
    if not company or not role:
        continue

    upsert_job_application(
        user_id=USER_ID,
        company=company,
        role=role,
        status=status,
        role_track=str(row["Role Track"]).strip() if pd.notna(row["Role Track"]) else "Other",
        source=str(row["Source"]).strip() if pd.notna(row["Source"]) else "",
        date_applied=normalize_tracker_date(row["Date Applied"]) if pd.notna(row["Date Applied"]) else "",
        contact_referral=str(row["Contact / Referral"]).strip() if pd.notna(row["Contact / Referral"]) else "",
        follow_up_date=normalize_tracker_date(row["Follow-up Date"]) if pd.notna(row["Follow-up Date"]) else "",
        job_link=str(row["Job Link"]).strip() if pd.notna(row["Job Link"]) else "",
        notes=str(row["Notes"]).strip() if pd.notna(row["Notes"]) else "",
    )
    imported += 1

print(f"Imported/updated {imported} applications into Neon!")