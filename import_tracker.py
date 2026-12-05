import argparse
from datetime import datetime
import os

import gspread
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy.dialects.postgresql import insert as pg_insert
from src.chatbot.database import sessionMaker
from src.chatbot.llm.tools import JobApplication

load_dotenv()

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
df = pd.DataFrame.from_records(worksheet.get_all_records(head=4))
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

now_time = datetime.now().strftime("%Y-%m-%d %H:%M")
imported = 0

with sessionMaker() as conn:
    for _, row in df.iterrows():
        company = str(row["Company"]).strip()
        role = str(row["Role"]).strip()
        status = str(row["Status"]).strip() if pd.notna(row["Status"]) else "Applied"
        if not company or not role:
            continue

        vals = {
            "user_id": USER_ID,
            "company": company,
            "role": role,
            "role_track": str(row["Role Track"]).strip() if pd.notna(row["Role Track"]) else "Other",
            "source": str(row["Source"]).strip() if pd.notna(row["Source"]) else None,
            "date_applied": str(row["Date Applied"]).strip()[:10] if pd.notna(row["Date Applied"]) else None,
            "status": status,
            "contact_referral": str(row["Contact / Referral"]).strip() if pd.notna(row["Contact / Referral"]) else None,
            "follow_up_date": str(row["Follow-up Date"]).strip()[:10] if pd.notna(row["Follow-up Date"]) else None,
            "job_link": str(row["Job Link"]).strip() if pd.notna(row["Job Link"]) else None,
            "notes": str(row["Notes"]).strip() if pd.notna(row["Notes"]) else None,
            "updated_at": now_time,
        }

        stmt = pg_insert(JobApplication).values(**vals).on_conflict_do_update(
            constraint="uq_user_company_role",
            set_={k: v for k, v in vals.items() if k not in {"user_id", "company", "role"}},
        )
        conn.execute(stmt)
        imported += 1
    conn.commit()

print(f"Imported/updated {imported} applications into Neon!")