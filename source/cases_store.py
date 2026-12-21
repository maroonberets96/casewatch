"""
Data access, UK statutory SLA engine (Awaab's Law & Housing Ombudsman Code),
repeat-property cluster detection, and Excel export for CaseWatch.

Replaces the need for separate paid Awaab's Law Compliance Auditing and
Customer Services / Complaints modules while adding automatic repeat-property
and block/scheme pattern flagging across CaseWatch's portfolio.
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import threading
from pathlib import Path
from typing import Any


def _resolve_app_root() -> Path:
    """Folder containing data/, backups/, exports/. Works from source and PyInstaller."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT: Path = _resolve_app_root()
DATA_DIR: Path = APP_ROOT / "data"
BACKUP_DIR: Path = APP_ROOT / "backups"
EXPORT_DIR: Path = APP_ROOT / "exports"
CSV_PATH: Path = DATA_DIR / "cases.csv"
PROPERTIES_CSV: Path = DATA_DIR / "properties.csv"
CONTRACTORS_CSV: Path = DATA_DIR / "contractors.csv"
SETTINGS_PATH: Path = DATA_DIR / "settings.json"

RECORD_TYPES: list[str] = [
    "Awaab's Law / Hazard",
    "Formal Complaint",
    "ASB / Neighbourhood",
]

HAZARD_CATEGORIES: list[str] = [
    "Damp & Mould - Condensation / Ventilation",
    "Damp & Mould - Penetrating / Roof / External Leak",
    "Damp & Mould - Rising / Structural",
    "Damp & Mould - Internal Plumbing Leak",
    "Emergency Hazard - Heating / Hot Water Loss",
    "Emergency Hazard - Electrical / Fire Safety",
    "Emergency Hazard - Severe Water Ingress / Structural",
    "Pest Infestation Linked to Disrepair",
    "Other HHSRS Hazard",
]

COMPLAINT_CATEGORIES: list[str] = [
    "Repairs & Maintenance Delay / Quality",
    "Damp, Mould & Property Condition",
    "Communication & Customer Service",
    "Rent, Service Charges & Account",
    "Estate Services, Cleaning & Communal Areas",
    "Anti-Social Behaviour (ASB) Handling",
    "Allocations, Lettings & Tenancy",
    "Contractor Conduct",
    "Other Complaint",
]

SEVERITIES: list[str] = [
    "Emergency (24 Hours)",
    "Significant (Awaab's Law 10 WD)",
    "Stage 1 Complaint (10 WD)",
    "Stage 2 Complaint (20 WD)",
    "Standard / Monitoring",
]

STAGES: list[str] = [
    "Reported / Logged",
    "Acknowledged / Triage",
    "Investigation Booked",
    "Investigation Complete",
    "Written Summary Sent",
    "Works / Remedy In Progress",
    "Post-Works Follow-Up",
    "Stage 1 Response Sent",
    "Stage 2 Escalated",
    "Stage 2 Final Response Sent",
    "Closed / Resolved",
]

OPEN_STAGES: set[str] = {s for s in STAGES if s != "Closed / Resolved"}

VULNERABILITY_FLAGS: list[str] = [
    "None Known",
    "Children Under 5 in Household",
    "Respiratory / Asthma / Health Condition",
    "Elderly Resident (65+)",
    "Disability / Mobility Impairment",
    "Pregnant Resident",
    "Multiple Vulnerabilities",
]

OUTCOMES: list[str] = [
    "",
    "Hazard Resolved Within Statutory SLA",
    "Hazard Resolved (Outside SLA)",
    "Upheld - Full Remedy Completed",
    "Partially Upheld - Remedy Completed",
    "Not Upheld",
    "Resolved Early / Informal Resolution",
    "Withdrawn / No Access After 3 Attempts",
]

CSV_FIELDS: list[str] = [
    "case_id",
    "record_type",
    "category",
    "severity",
    "stage",
    "prop_key",
    "property_address",
    "postcode",
    "scheme_name",
    "tenant_name",
    "tenant_contact",
    "vulnerability",
    "reported_date",
    "acknowledged_date",
    "investigation_date",
    "written_summary_date",
    "works_start_date",
    "works_complete_date",
    "followup_date",
    "closed_date",
    "extension_days",
    "assigned_officer",
    "contractor",
    "pyramid_ref",
    "summary",
    "description",
    "root_cause",
    "findings_and_actions",
    "tenant_remedy_learning",
    "outcome",
    "updated_at",
    "activity_log",
]

# England & Wales Bank Holidays (2025-2028) for accurate UK working-day SLA calculations
UK_BANK_HOLIDAYS: set[dt.date] = {
    # 2025
    dt.date(2025, 1, 1), dt.date(2025, 4, 18), dt.date(2025, 4, 21),
    dt.date(2025, 5, 5), dt.date(2025, 5, 26), dt.date(2025, 8, 25),
    dt.date(2025, 12, 25), dt.date(2025, 12, 26),
    # 2026
    dt.date(2026, 1, 1), dt.date(2026, 4, 3), dt.date(2026, 4, 6),
    dt.date(2026, 5, 4), dt.date(2026, 5, 25), dt.date(2026, 8, 31),
    dt.date(2026, 12, 25), dt.date(2026, 12, 28),
    # 2027
    dt.date(2027, 1, 1), dt.date(2027, 3, 26), dt.date(2027, 3, 29),
    dt.date(2027, 5, 3), dt.date(2027, 5, 31), dt.date(2027, 8, 30),
    dt.date(2027, 12, 27), dt.date(2027, 12, 28),
    # 2028
    dt.date(2028, 1, 3), dt.date(2028, 4, 14), dt.date(2028, 4, 17),
    dt.date(2028, 5, 1), dt.date(2028, 5, 29), dt.date(2028, 8, 28),
    dt.date(2028, 12, 25), dt.date(2028, 12, 26),
}


def now_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_iso() -> str:
    return dt.date.today().strftime("%Y-%m-%d")


def parse_date(val: str | None) -> dt.date | None:
    if not val:
        return None
    s = val.strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def format_uk_date(val: str | dt.date | None) -> str:
    if isinstance(val, dt.date):
        return val.strftime("%d/%m/%Y")
    d = parse_date(val)
    return d.strftime("%d/%m/%Y") if d else "—"


def is_working_day(d: dt.date) -> bool:
    return d.weekday() < 5 and d not in UK_BANK_HOLIDAYS


def add_working_days(start: dt.date, working_days: int) -> dt.date:
    """Add N UK working days (excluding weekends & England/Wales bank holidays)."""
    current = start
    remaining = max(0, int(working_days))
    while remaining > 0:
        current += dt.timedelta(days=1)
        if is_working_day(current):
            remaining -= 1
    return current


def working_days_between(start: dt.date, end: dt.date) -> int:
    """Signed working days from start to end (negative if end < start)."""
    if start == end:
        return 0
    sign = 1 if end > start else -1
    cur = min(start, end)
    target = max(start, end)
    count = 0
    while cur < target:
        cur += dt.timedelta(days=1)
        if is_working_day(cur):
            count += 1
    return count * sign


def infer_scheme_name(prop_key: str, address: str) -> str:
    """Group individual rooms/flats into their parent scheme/block for cluster alerts."""
    pk = (prop_key or "").upper().strip()
    addr = (address or "").strip()
    if pk.startswith("PIN58"):
        return "Pine Lodge (Hostel)"
    if pk.startswith("WIL061"):
        return "Willow House (Hostel)"
    if pk.startswith("ASH011"):
        return "Ash Lodge (Hostel)"
    if pk.startswith("HAW"):
        return "Hawthorn House (Hostel)"
    if pk.startswith("OAK"):
        return "Oak House"
    if pk.startswith("MAP"):
        return "Maple Court"
    if pk.startswith("CED"):
        return "Cedar Walk"
    if pk.startswith("ELM"):
        return "Elm Close"
    if pk.startswith("ROW"):
        return "Rowan Place"
    if pk.startswith("ALD"):
        return "Alder Court"
    if pk.startswith("SYC"):
        return "Sycamore Terrace"
    if pk.startswith("BIR"):
        return "Birch Road"
    if pk.startswith("CHE"):
        return "Chestnut Road"
    if pk.startswith("HAZ"):
        return "Hazel Road"
    if pk.startswith("LIN"):
        return "Linden Road"
    if pk.startswith("POP"):
        return "Poplar Road"
    if pk.startswith("LAU"):
        return "Laurel Drive"
    return addr or "Street Property"


def compute_sla_profile(row: dict[str, str], ref_date: dt.date | None = None) -> dict[str, Any]:
    """
    Calculate statutory milestones, next deadline, working days remaining/overdue,
    and overall SLA compliance status for Awaab's Law or Ombudsman Complaints.
    """
    today = ref_date or dt.date.today()
    rec_type = row.get("record_type", "Awaab's Law / Hazard")
    severity = row.get("severity", "Significant (Awaab's Law 10 WD)")
    stage = row.get("stage", "Reported / Logged")
    reported = parse_date(row.get("reported_date")) or today
    ack_date = parse_date(row.get("acknowledged_date"))
    inv_date = parse_date(row.get("investigation_date"))
    sum_date = parse_date(row.get("written_summary_date"))
    works_start = parse_date(row.get("works_start_date"))
    works_done = parse_date(row.get("works_complete_date"))
    closed_date = parse_date(row.get("closed_date"))
    try:
        ext_days = max(0, int(row.get("extension_days") or 0))
    except ValueError:
        ext_days = 0

    milestones: list[dict[str, Any]] = []
    next_label = "Monitoring"
    next_due: dt.date | None = None
    any_breach = False

    if rec_type == "Awaab's Law / Hazard":
        is_emergency = severity.startswith("Emergency")
        if is_emergency:
            # 24-hour emergency hazard make-safe
            em_due = reported + dt.timedelta(days=1)
            done_dt = works_start or works_done or closed_date
            late = (done_dt > em_due) if done_dt else (today > em_due)
            if late:
                any_breach = True
            milestones.append({
                "name": "Emergency Make-Safe (24h)",
                "due_date": format_uk_date(em_due),
                "completed_date": format_uk_date(done_dt) if done_dt else "",
                "status": "Completed Late" if (done_dt and late) else ("Completed" if done_dt else ("Overdue" if late else "Pending")),
            })
            if not done_dt:
                next_label = "Emergency Make-Safe (24h)"
                next_due = em_due
        else:
            # Significant Damp/Mould Hazard under Awaab's Law:
            # 1) Investigation within 10 working days of report
            inv_due = add_working_days(reported, 10 + ext_days)
            inv_late = (inv_date > inv_due) if inv_date else (today > inv_due)
            if inv_late:
                any_breach = True
            milestones.append({
                "name": "Hazard Investigation (10 WD)",
                "due_date": format_uk_date(inv_due),
                "completed_date": format_uk_date(inv_date) if inv_date else "",
                "status": "Completed Late" if (inv_date and inv_late) else ("Completed" if inv_date else ("Overdue" if inv_late else "Pending")),
            })

            # 2) Written summary to tenant within 3 working days of investigation completion
            base_for_summary = inv_date or inv_due
            sum_due = add_working_days(base_for_summary, 3)
            sum_late = (sum_date > sum_due) if sum_date else (inv_date is not None and today > sum_due)
            if sum_late:
                any_breach = True
            milestones.append({
                "name": "Written Summary to Tenant (3 WD)",
                "due_date": format_uk_date(sum_due),
                "completed_date": format_uk_date(sum_date) if sum_date else "",
                "status": "Completed Late" if (sum_date and sum_late) else ("Completed" if sum_date else ("Overdue" if sum_late else "Pending")),
            })

            # 3) Safety / Preventative Works start within 5 working days of investigation completion
            wrk_due = add_working_days(base_for_summary, 5)
            wrk_done_or_started = works_start or works_done or closed_date
            wrk_late = (wrk_done_or_started > wrk_due) if wrk_done_or_started else (inv_date is not None and today > wrk_due)
            if wrk_late:
                any_breach = True
            milestones.append({
                "name": "Begin Preventative Works (5 WD)",
                "due_date": format_uk_date(wrk_due),
                "completed_date": format_uk_date(wrk_done_or_started) if wrk_done_or_started else "",
                "status": "Completed Late" if (wrk_done_or_started and wrk_late) else ("Completed" if wrk_done_or_started else ("Overdue" if wrk_late else "Pending")),
            })

            if not inv_date:
                next_label = "Investigation Due (10 WD)"
                next_due = inv_due
            elif not sum_date:
                next_label = "Written Summary Due (3 WD)"
                next_due = sum_due
            elif not wrk_done_or_started:
                next_label = "Works Start Due (5 WD)"
                next_due = wrk_due
            elif not closed_date:
                next_label = "Works Completion / Follow-Up"
                next_due = add_working_days(wrk_done_or_started, 15)
    else:
        # Formal Complaint / ASB under Housing Ombudsman Complaint Handling Code
        is_stage2 = severity == "Stage 2 Complaint (20 WD)" or stage in ("Stage 2 Escalated", "Stage 2 Final Response Sent")
        ack_due = add_working_days(reported, 5)
        ack_late = (ack_date > ack_due) if ack_date else (today > ack_due)
        if ack_late:
            any_breach = True
        milestones.append({
            "name": "Formal Acknowledgement (5 WD)",
            "due_date": format_uk_date(ack_due),
            "completed_date": format_uk_date(ack_date) if ack_date else "",
            "status": "Completed Late" if (ack_date and ack_late) else ("Completed" if ack_date else ("Overdue" if ack_late else "Pending")),
        })

        resp_wd = 20 if is_stage2 else 10
        resp_base = ack_date or ack_due
        resp_due = add_working_days(resp_base, resp_wd + ext_days)
        resp_done = sum_date or closed_date
        resp_late = (resp_done > resp_due) if resp_done else (today > resp_due)
        if resp_late:
            any_breach = True
        resp_title = f"Stage {'2 Final' if is_stage2 else '1'} Response ({resp_wd} WD)"
        milestones.append({
            "name": resp_title,
            "due_date": format_uk_date(resp_due),
            "completed_date": format_uk_date(resp_done) if resp_done else "",
            "status": "Completed Late" if (resp_done and resp_late) else ("Completed" if resp_done else ("Overdue" if resp_late else "Pending")),
        })

        if not ack_date:
            next_label = "Acknowledge Complaint (5 WD)"
            next_due = ack_due
        elif not resp_done:
            next_label = resp_title
            next_due = resp_due
        elif not closed_date:
            next_label = "Remedy / Action Closure"
            next_due = add_working_days(resp_done, 10)

    is_closed = stage == "Closed / Resolved"
    if is_closed:
        sla_status = "Completed Late" if any_breach else "Completed Within SLA"
        days_left = 0
        badge_text = "Closed (SLA Breach)" if any_breach else "Met Statutory SLA"
    else:
        if next_due is None:
            next_due = add_working_days(reported, 10)
        days_left = working_days_between(today, next_due)
        if today > next_due or any_breach:
            sla_status = "Overdue"
            overdue_wd = abs(working_days_between(next_due, today))
            badge_text = f"OVERDUE ({max(1, overdue_wd)} WD)" if today > next_due else "PRIOR STEP LATE"
        elif days_left <= 2:
            sla_status = "Due Soon"
            badge_text = "DUE TODAY" if days_left == 0 else f"DUE IN {days_left} WD"
        else:
            sla_status = "On Track"
            badge_text = f"{days_left} WD left"

    return {
        "sla_status": sla_status,
        "next_milestone": next_label,
        "next_due_iso": next_due.strftime("%Y-%m-%d") if next_due else "",
        "next_due_uk": format_uk_date(next_due) if next_due else "—",
        "working_days_left": days_left,
        "badge_text": badge_text,
        "any_breach": any_breach,
        "milestones": milestones,
    }


class CaseStore:
    """Thread-safe CSV data store with atomic writes, daily backups, and portfolio analytics."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        self._ensure_csv()
        self._daily_backup_if_needed()

    def _ensure_csv(self) -> None:
        if not CSV_PATH.exists():
            self._write_all_unlocked([])
            self._seed_sample_cases_if_empty()

    def _seed_sample_cases_if_empty(self) -> None:
        """
        Seed realistic demonstration records linked to sample properties & contractors
        on very first launch so the dashboard, Awaab's Law timers, and Repeat Property
        alerts are immediately visible. Staff can edit or delete them at any time.
        """
        today = dt.date.today()
        d_8_ago = today - dt.timedelta(days=10)
        d_4_ago = today - dt.timedelta(days=5)
        d_2_ago = today - dt.timedelta(days=2)
        d_25_ago = today - dt.timedelta(days=32)
        d_18_ago = today - dt.timedelta(days=22)

        samples = [
            {
                "case_id": "CW-HZ-0001",
                "record_type": "Awaab's Law / Hazard",
                "category": "Damp & Mould - Penetrating / Roof / External Leak",
                "severity": "Significant (Awaab's Law 10 WD)",
                "stage": "Investigation Complete",
                "prop_key": "MAP014",
                "property_address": "Flat 14, Maple Court",
                "postcode": "AB1 3EF",
                "scheme_name": "Maple Court",
                "tenant_name": "Resident - Flat 14 Maple Court",
                "tenant_contact": "07700 900114",
                "vulnerability": "Children Under 5 in Household",
                "reported_date": d_8_ago.strftime("%Y-%m-%d"),
                "acknowledged_date": (d_8_ago + dt.timedelta(days=1)).strftime("%Y-%m-%d"),
                "investigation_date": d_2_ago.strftime("%Y-%m-%d"),
                "written_summary_date": "",
                "works_start_date": "",
                "works_complete_date": "",
                "followup_date": "",
                "closed_date": "",
                "extension_days": "0",
                "assigned_officer": "Housing & Technical Officer",
                "contractor": "Northgate Maintenance Ltd",
                "pyramid_ref": "PYR-2026-4102",
                "summary": "Black mould around bedroom window reveal and external flank wall",
                "description": "Tenant reported recurring black mould growth in rear bedroom following heavy rain. Child under 5 in household.",
                "root_cause": "Defective external rainwater hopper head and perished mortar pointing on rear elevation.",
                "findings_and_actions": "Inspection completed. Anti-fungal wash and stain block ordered alongside external hopper replacement.",
                "tenant_remedy_learning": "Issue Awaab's Law 3-working-day written summary to resident and confirm contractor start date.",
                "outcome": "",
                "updated_at": now_iso(),
                "activity_log": json.dumps([
                    {"ts": d_8_ago.strftime("%Y-%m-%d 09:30:00"), "note": "Case logged (CW-HZ-0001) - Significant (Awaab's Law 10 WD)."},
                    {"ts": d_2_ago.strftime("%Y-%m-%d 14:15:00"), "note": "Inspection completed on site. Written summary due within 3 working days."},
                ]),
            },
            {
                "case_id": "CW-HZ-0002",
                "record_type": "Awaab's Law / Hazard",
                "category": "Damp & Mould - Condensation / Ventilation",
                "severity": "Significant (Awaab's Law 10 WD)",
                "stage": "Closed / Resolved",
                "prop_key": "MAP014",
                "property_address": "Flat 14, Maple Court",
                "postcode": "AB1 3EF",
                "scheme_name": "Maple Court",
                "tenant_name": "Resident - Flat 14 Maple Court",
                "tenant_contact": "07700 900114",
                "vulnerability": "Children Under 5 in Household",
                "reported_date": d_25_ago.strftime("%Y-%m-%d"),
                "acknowledged_date": d_25_ago.strftime("%Y-%m-%d"),
                "investigation_date": (d_25_ago + dt.timedelta(days=4)).strftime("%Y-%m-%d"),
                "written_summary_date": (d_25_ago + dt.timedelta(days=5)).strftime("%Y-%m-%d"),
                "works_start_date": (d_25_ago + dt.timedelta(days=7)).strftime("%Y-%m-%d"),
                "works_complete_date": d_18_ago.strftime("%Y-%m-%d"),
                "followup_date": d_8_ago.strftime("%Y-%m-%d"),
                "closed_date": d_18_ago.strftime("%Y-%m-%d"),
                "extension_days": "0",
                "assigned_officer": "Housing & Technical Officer",
                "contractor": "Riverview Property Services",
                "pyramid_ref": "PYR-2026-3890",
                "summary": "Bathroom extractor fan failure and ceiling condensation",
                "description": "Bathroom humidistat fan not operating; surface mould above shower.",
                "root_cause": "Failed bathroom extractor unit.",
                "findings_and_actions": "Installed new continuous-running humidistat extractor fan and treated ceiling.",
                "tenant_remedy_learning": "Follow-up inspection triggered repeat case CW-HZ-0001 in bedroom (penetrating damp).",
                "outcome": "Hazard Resolved Within Statutory SLA",
                "updated_at": now_iso(),
                "activity_log": json.dumps([
                    {"ts": d_25_ago.strftime("%Y-%m-%d 10:00:00"), "note": "Logged initial damp report at Flat 14 Maple Court."},
                    {"ts": d_18_ago.strftime("%Y-%m-%d 16:00:00"), "note": "Extractor replacement and mould wash completed within SLA."},
                ]),
            },
            {
                "case_id": "CW-HZ-0003",
                "record_type": "Awaab's Law / Hazard",
                "category": "Emergency Hazard - Heating / Hot Water Loss",
                "severity": "Emergency (24 Hours)",
                "stage": "Works / Remedy In Progress",
                "prop_key": "PIN5812",
                "property_address": "Rm 12, Pine Lodge, 58 Pine Road",
                "postcode": "AB2 3GH",
                "scheme_name": "Pine Lodge (Hostel)",
                "tenant_name": "Resident - Rm 12",
                "tenant_contact": "07700 900212",
                "vulnerability": "Elderly Resident (65+)",
                "reported_date": today.strftime("%Y-%m-%d"),
                "acknowledged_date": today.strftime("%Y-%m-%d"),
                "investigation_date": today.strftime("%Y-%m-%d"),
                "written_summary_date": "",
                "works_start_date": "",
                "works_complete_date": "",
                "followup_date": "",
                "closed_date": "",
                "extension_days": "0",
                "assigned_officer": "Hostel Support Officer",
                "contractor": "Apex Heating & Gas Ltd",
                "pyramid_ref": "PYR-2026-4188",
                "summary": "Total heating loss in Room 12 and adjacent wing",
                "description": "Radiator circuit pressure drop affecting Room 12; temporary oil-filled heaters delivered pending valve replacement.",
                "root_cause": "Zone valve actuator failure in plant room.",
                "findings_and_actions": "Apex Heating & Gas attending under 24-hour emergency callout.",
                "tenant_remedy_learning": "Check entire floor wing pressure after valve replacement.",
                "outcome": "",
                "updated_at": now_iso(),
                "activity_log": json.dumps([
                    {"ts": now_iso(), "note": "Emergency 24-hour hazard logged. Contractor dispatched."},
                ]),
            },
            {
                "case_id": "CW-CP-0001",
                "record_type": "Formal Complaint",
                "category": "Repairs & Maintenance Delay / Quality",
                "severity": "Stage 1 Complaint (10 WD)",
                "stage": "Acknowledged / Triage",
                "prop_key": "CED019",
                "property_address": "Flat 19, Cedar Walk",
                "postcode": "AB1 4GH",
                "scheme_name": "Cedar Walk",
                "tenant_name": "Resident - Flat 19 Cedar Walk",
                "tenant_contact": "07700 900319",
                "vulnerability": "None Known",
                "reported_date": d_4_ago.strftime("%Y-%m-%d"),
                "acknowledged_date": d_2_ago.strftime("%Y-%m-%d"),
                "investigation_date": "",
                "written_summary_date": "",
                "works_start_date": "",
                "works_complete_date": "",
                "followup_date": "",
                "closed_date": "",
                "extension_days": "0",
                "assigned_officer": "Housing Services Manager",
                "contractor": "Beacon Building Services Ltd",
                "pyramid_ref": "PYR-2026-4055",
                "summary": "Stage 1 Complaint regarding missed kitchen leak follow-up appointment",
                "description": "Resident raised formal Stage 1 complaint after operative did not attend scheduled afternoon slot to make good kitchen ceiling.",
                "root_cause": "Contractor scheduling conflict not communicated to resident in advance.",
                "findings_and_actions": "Acknowledgement letter sent within 5 WD. Re-booked priority slot and reviewing contractor KPI.",
                "tenant_remedy_learning": "Require 24h confirmation text from contractor before plastering follow-up visits.",
                "outcome": "",
                "updated_at": now_iso(),
                "activity_log": json.dumps([
                    {"ts": d_4_ago.strftime("%Y-%m-%d 11:20:00"), "note": "Stage 1 Complaint logged under Housing Ombudsman Code."},
                    {"ts": d_2_ago.strftime("%Y-%m-%d 15:05:00"), "note": "Formal written acknowledgement issued within 5 working days."},
                ]),
            },
        ]
        self._write_all_unlocked(samples)

    # ---------- Reference Data (CaseWatch Properties & Contractors) ----------
    def get_properties(self) -> list[dict[str, str]]:
        if not PROPERTIES_CSV.exists():
            return []
        out: list[dict[str, str]] = []
        with PROPERTIES_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                pk = (row.get("Prop Key") or "").strip()
                prop = (row.get("Property") or "").strip()
                pc = (row.get("Postcode") or "").strip()
                if pk or prop:
                    out.append({
                        "prop_key": pk,
                        "address": prop,
                        "postcode": pc,
                        "scheme": infer_scheme_name(pk, prop),
                    })
        return out

    def get_contractors(self) -> list[dict[str, str]]:
        if not CONTRACTORS_CSV.exists():
            return []
        out: list[dict[str, str]] = []
        with CONTRACTORS_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                company = (row.get("Company") or "").strip()
                name = (row.get("Name") or "").strip()
                phone = (row.get("Phone") or "").strip()
                if company or name:
                    out.append({
                        "company": company or name,
                        "contact": name,
                        "phone": phone,
                    })
        return out

    # ---------- Settings ----------
    def get_settings(self) -> dict[str, Any]:
        defaults = {"theme": "system", "default_officer": ""}
        if not SETTINGS_PATH.exists():
            return defaults
        try:
            with SETTINGS_PATH.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
        return defaults

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.get_settings()
            if isinstance(patch, dict):
                current.update(patch)
            tmp = SETTINGS_PATH.with_suffix(".json.tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(current, f, indent=2)
            os.replace(tmp, SETTINGS_PATH)
            return current

    # ---------- Low-level atomic CSV I/O ----------
    def _read_all_unlocked(self) -> list[dict[str, str]]:
        if not CSV_PATH.exists():
            return []
        with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            rows: list[dict[str, str]] = []
            for r in reader:
                clean = {k: (r.get(k) or "") for k in CSV_FIELDS}
                if not clean.get("scheme_name"):
                    clean["scheme_name"] = infer_scheme_name(clean.get("prop_key", ""), clean.get("property_address", ""))
                rows.append(clean)
            return rows

    def _write_all_unlocked(self, rows: list[dict[str, str]]) -> None:
        tmp_path = CSV_PATH.with_suffix(".csv.tmp")
        with tmp_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: (r.get(k) or "") for k in CSV_FIELDS})
        os.replace(tmp_path, CSV_PATH)

    def _daily_backup_if_needed(self) -> None:
        if not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0:
            return
        stamp = dt.date.today().strftime("%Y-%m-%d")
        dest = BACKUP_DIR / f"cases_{stamp}.csv"
        if not dest.exists():
            shutil.copy2(CSV_PATH, dest)
        cutoff = dt.date.today() - dt.timedelta(days=60)
        for p in BACKUP_DIR.glob("cases_*.csv"):
            try:
                date_part = p.stem.replace("cases_", "")
                file_date = dt.datetime.strptime(date_part, "%Y-%m-%d").date()
                if file_date < cutoff:
                    p.unlink()
            except ValueError:
                continue

    # ---------- ID Generation ----------
    def _next_id(self, rows: list[dict[str, str]], record_type: str) -> str:
        prefix = "CW-HZ-" if record_type == "Awaab's Law / Hazard" else "CW-CP-"
        max_n = 0
        for r in rows:
            cid = r.get("case_id", "")
            if cid.startswith(prefix):
                tail = cid[len(prefix):]
                if tail.isdigit():
                    max_n = max(max_n, int(tail))
        return f"{prefix}{max_n + 1:04d}"

    # ---------- Enrichment with SLA & Repeat Property Signals ----------
    def _enrich_rows(self, rows: list[dict[str, str]]) -> list[dict[str, Any]]:
        prop_counts: dict[str, int] = {}
        scheme_counts: dict[str, int] = {}
        for r in rows:
            pk = (r.get("prop_key") or "").strip().upper()
            sc = (r.get("scheme_name") or "").strip()
            if pk:
                prop_counts[pk] = prop_counts.get(pk, 0) + 1
            if sc:
                scheme_counts[sc] = scheme_counts.get(sc, 0) + 1

        enriched: list[dict[str, Any]] = []
        for r in rows:
            item: dict[str, Any] = dict(r)
            sla = compute_sla_profile(r)
            item.update(sla)
            pk = (r.get("prop_key") or "").strip().upper()
            sc = (r.get("scheme_name") or "").strip()
            item["property_case_count"] = prop_counts.get(pk, 1) if pk else 1
            item["scheme_case_count"] = scheme_counts.get(sc, 1) if sc else 1
            item["is_repeat_property"] = item["property_case_count"] >= 2
            item["is_scheme_cluster"] = item["scheme_case_count"] >= 3
            try:
                item["activity"] = json.loads(r.get("activity_log") or "[]")
            except Exception:
                item["activity"] = []
            enriched.append(item)
        return enriched

    # ---------- CRUD ----------
    def list_cases(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._read_all_unlocked()
        rows.sort(key=lambda r: (r.get("reported_date", ""), r.get("case_id", "")), reverse=True)
        return self._enrich_rows(rows)

    def create_case(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            rows = self._read_all_unlocked()
            rec_type = (payload.get("record_type") or "Awaab's Law / Hazard").strip()
            if rec_type not in RECORD_TYPES:
                rec_type = RECORD_TYPES[0]
            cid = self._next_id(rows, rec_type)
            now = now_iso()
            rep_date = (payload.get("reported_date") or today_iso()).strip()
            prop_key = (payload.get("prop_key") or "").strip().upper()
            prop_addr = (payload.get("property_address") or "").strip()
            postcode = (payload.get("postcode") or "").strip().upper()
            scheme = (payload.get("scheme_name") or "").strip() or infer_scheme_name(prop_key, prop_addr)
            severity = (payload.get("severity") or SEVERITIES[1]).strip()
            stage = (payload.get("stage") or STAGES[0]).strip()

            initial_log = [{
                "ts": now,
                "note": f"Case {cid} logged ({rec_type} | {severity}).",
            }]
            row: dict[str, str] = {
                "case_id": cid,
                "record_type": rec_type,
                "category": (payload.get("category") or "").strip() or HAZARD_CATEGORIES[0],
                "severity": severity,
                "stage": stage,
                "prop_key": prop_key,
                "property_address": prop_addr,
                "postcode": postcode,
                "scheme_name": scheme,
                "tenant_name": (payload.get("tenant_name") or "").strip(),
                "tenant_contact": (payload.get("tenant_contact") or "").strip(),
                "vulnerability": (payload.get("vulnerability") or "None Known").strip(),
                "reported_date": rep_date,
                "acknowledged_date": (payload.get("acknowledged_date") or "").strip(),
                "investigation_date": (payload.get("investigation_date") or "").strip(),
                "written_summary_date": (payload.get("written_summary_date") or "").strip(),
                "works_start_date": (payload.get("works_start_date") or "").strip(),
                "works_complete_date": (payload.get("works_complete_date") or "").strip(),
                "followup_date": (payload.get("followup_date") or "").strip(),
                "closed_date": today_iso() if stage == "Closed / Resolved" else (payload.get("closed_date") or "").strip(),
                "extension_days": str(max(0, int(payload.get("extension_days") or 0))),
                "assigned_officer": (payload.get("assigned_officer") or "").strip(),
                "contractor": (payload.get("contractor") or "").strip(),
                "pyramid_ref": (payload.get("pyramid_ref") or "").strip(),
                "summary": (payload.get("summary") or "").strip(),
                "description": (payload.get("description") or "").strip(),
                "root_cause": (payload.get("root_cause") or "").strip(),
                "findings_and_actions": (payload.get("findings_and_actions") or "").strip(),
                "tenant_remedy_learning": (payload.get("tenant_remedy_learning") or "").strip(),
                "outcome": (payload.get("outcome") or "").strip(),
                "updated_at": now,
                "activity_log": json.dumps(initial_log, ensure_ascii=False),
            }
            rows.append(row)
            self._write_all_unlocked(rows)
            self._daily_backup_if_needed()
            return self._enrich_rows(rows)[-1]

    def update_case(self, case_id: str, patch: dict[str, Any], activity_note: str | None = None) -> dict[str, Any]:
        with self._lock:
            rows = self._read_all_unlocked()
            target: dict[str, str] | None = None
            for r in rows:
                if r.get("case_id") == case_id:
                    target = r
                    break
            if target is None:
                raise KeyError(f"Case not found: {case_id}")

            now = now_iso()
            old_stage = target.get("stage", "")
            old_sev = target.get("severity", "")

            editable = [
                "record_type", "category", "severity", "stage",
                "prop_key", "property_address", "postcode", "scheme_name",
                "tenant_name", "tenant_contact", "vulnerability",
                "reported_date", "acknowledged_date", "investigation_date",
                "written_summary_date", "works_start_date", "works_complete_date",
                "followup_date", "closed_date", "extension_days",
                "assigned_officer", "contractor", "pyramid_ref",
                "summary", "description", "root_cause",
                "findings_and_actions", "tenant_remedy_learning", "outcome",
            ]
            for k in editable:
                if k in patch and patch[k] is not None:
                    target[k] = str(patch[k]).strip()

            if "prop_key" in patch or "property_address" in patch:
                if not patch.get("scheme_name"):
                    target["scheme_name"] = infer_scheme_name(target.get("prop_key", ""), target.get("property_address", ""))

            new_stage = target.get("stage", "")
            t_today = today_iso()
            # Auto-stamp milestone dates when stage advances if not already set
            if new_stage == "Acknowledged / Triage" and not target.get("acknowledged_date"):
                target["acknowledged_date"] = t_today
            elif new_stage == "Investigation Complete" and not target.get("investigation_date"):
                target["investigation_date"] = t_today
            elif new_stage in ("Written Summary Sent", "Stage 1 Response Sent", "Stage 2 Final Response Sent") and not target.get("written_summary_date"):
                target["written_summary_date"] = t_today
            elif new_stage == "Works / Remedy In Progress" and not target.get("works_start_date"):
                target["works_start_date"] = t_today
            elif new_stage == "Closed / Resolved" and not target.get("closed_date"):
                target["closed_date"] = t_today
            elif new_stage != "Closed / Resolved" and old_stage == "Closed / Resolved":
                target["closed_date"] = ""

            try:
                log = json.loads(target.get("activity_log") or "[]")
            except Exception:
                log = []

            changes: list[str] = []
            if new_stage != old_stage:
                changes.append(f"Stage changed: {old_stage} -> {new_stage}")
            if target.get("severity") != old_sev:
                changes.append(f"Severity changed: {old_sev} -> {target.get('severity')}")
            if activity_note and activity_note.strip():
                changes.append(activity_note.strip())
            if changes:
                log.append({"ts": now, "note": " | ".join(changes)})

            target["updated_at"] = now
            target["activity_log"] = json.dumps(log, ensure_ascii=False)
            self._write_all_unlocked(rows)
            enriched = self._enrich_rows(rows)
            for item in enriched:
                if item["case_id"] == case_id:
                    return item
            raise KeyError(case_id)

    def add_note(self, case_id: str, note: str) -> dict[str, Any]:
        clean = (note or "").strip()
        if not clean:
            raise ValueError("Note cannot be empty.")
        return self.update_case(case_id, {}, activity_note=clean)

    def delete_case(self, case_id: str) -> bool:
        with self._lock:
            rows = self._read_all_unlocked()
            kept = [r for r in rows if r.get("case_id") != case_id]
            if len(kept) == len(rows):
                return False
            self._write_all_unlocked(kept)
            return True

    # ---------- Repeat Property Watchlist & Portfolio Analytics ----------
    def get_dashboard_summary(self) -> dict[str, Any]:
        cases = self.list_cases()
        open_cases = [c for c in cases if c["stage"] in OPEN_STAGES]
        closed_cases = [c for c in cases if c["stage"] == "Closed / Resolved"]
        hazards_open = [c for c in open_cases if c["record_type"] == "Awaab's Law / Hazard"]
        complaints_open = [c for c in open_cases if c["record_type"] != "Awaab's Law / Hazard"]

        overdue = [c for c in open_cases if c["sla_status"] == "Overdue"]
        due_soon = [c for c in open_cases if c["sla_status"] == "Due Soon"]
        vulnerable_open = [c for c in open_cases if c.get("vulnerability") and c.get("vulnerability") != "None Known"]

        # SLA Compliance % across all cases that have either closed or had a milestone due
        compliant_count = sum(1 for c in cases if not c.get("any_breach"))
        sla_compliance_pct = round((compliant_count / len(cases)) * 100, 1) if cases else 100.0

        # Repeat property aggregation
        by_prop: dict[str, dict[str, Any]] = {}
        by_scheme: dict[str, dict[str, Any]] = {}
        for c in cases:
            pk = (c.get("prop_key") or "").strip().upper()
            if pk:
                entry = by_prop.setdefault(pk, {
                    "prop_key": pk,
                    "property_address": c.get("property_address", ""),
                    "postcode": c.get("postcode", ""),
                    "scheme_name": c.get("scheme_name", ""),
                    "total_cases": 0,
                    "open_cases": 0,
                    "hazard_cases": 0,
                    "complaint_cases": 0,
                    "latest_reported": "",
                    "case_ids": [],
                    "categories": set(),
                })
                entry["total_cases"] += 1
                if c["stage"] in OPEN_STAGES:
                    entry["open_cases"] += 1
                if c["record_type"] == "Awaab's Law / Hazard":
                    entry["hazard_cases"] += 1
                else:
                    entry["complaint_cases"] += 1
                if c.get("reported_date", "") > entry["latest_reported"]:
                    entry["latest_reported"] = c.get("reported_date", "")
                entry["case_ids"].append(c["case_id"])
                if c.get("category"):
                    entry["categories"].add(c["category"])

            sc = (c.get("scheme_name") or "Street Property").strip()
            sc_entry = by_scheme.setdefault(sc, {
                "scheme_name": sc,
                "total_cases": 0,
                "open_cases": 0,
                "properties_affected": set(),
            })
            sc_entry["total_cases"] += 1
            if c["stage"] in OPEN_STAGES:
                sc_entry["open_cases"] += 1
            if pk:
                sc_entry["properties_affected"].add(pk)

        repeat_properties = []
        for pk, info in by_prop.items():
            if info["total_cases"] >= 2:
                repeat_properties.append({
                    **info,
                    "categories": sorted(info["categories"]),
                })
        repeat_properties.sort(key=lambda x: (x["open_cases"], x["total_cases"]), reverse=True)

        scheme_clusters = []
        for sc, info in by_scheme.items():
            scheme_clusters.append({
                "scheme_name": sc,
                "total_cases": info["total_cases"],
                "open_cases": info["open_cases"],
                "unique_units": len(info["properties_affected"]),
            })
        scheme_clusters.sort(key=lambda x: x["total_cases"], reverse=True)

        by_category: dict[str, int] = {}
        by_stage: dict[str, int] = {}
        for c in cases:
            cat = c.get("category") or "Other"
            by_category[cat] = by_category.get(cat, 0) + 1
            st = c.get("stage") or "Reported / Logged"
            by_stage[st] = by_stage.get(st, 0) + 1

        return {
            "total": len(cases),
            "open": len(open_cases),
            "closed": len(closed_cases),
            "hazards_open": len(hazards_open),
            "complaints_open": len(complaints_open),
            "overdue": len(overdue),
            "due_soon": len(due_soon),
            "vulnerable_open": len(vulnerable_open),
            "sla_compliance_pct": sla_compliance_pct,
            "repeat_property_count": len(repeat_properties),
            "repeat_properties": repeat_properties,
            "scheme_clusters": scheme_clusters[:10],
            "by_category": dict(sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)),
            "by_stage": by_stage,
        }

    # ---------- Statutory Tenant Written Summary / Acknowledgement Generator ----------
    def build_statutory_letter_html(self, case_id: str) -> str:
        cases = self.list_cases()
        case = next((c for c in cases if c["case_id"] == case_id), None)
        if not case:
            raise KeyError(f"Case not found: {case_id}")

        esc = html.escape
        is_hazard = case["record_type"] == "Awaab's Law / Hazard"
        doc_title = (
            "Awaab's Law — Written Investigation Summary for Resident"
            if is_hazard
            else "Formal Complaint Acknowledgement & Stage Summary"
        )
        legal_subtitle = (
            "Issued pursuant to the Social Housing (Regulation) Act / Awaab's Law (3 Working Days Written Summary Requirement)"
            if is_hazard
            else "Issued pursuant to the Housing Ombudsman Service Complaint Handling Code"
        )

        milestones_rows = "".join(
            f"""
            <tr>
              <td>{esc(m['name'])}</td>
              <td><strong>{esc(m['due_date'])}</strong></td>
              <td>{esc(m['completed_date'] or 'Pending')}</td>
              <td>{esc(m['status'])}</td>
            </tr>
            """
            for m in case.get("milestones", [])
        )

        return f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="UTF-8">
<title>{esc(case['case_id'])} - {esc(doc_title)}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
    color: #1d1d1f;
    line-height: 1.5;
    margin: 0;
    padding: 28px;
    background: #ffffff;
    font-size: 13px;
  }}
  .toolbar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #f5f5f7;
    border: 1px solid #d2d2d7;
    padding: 10px 16px;
    border-radius: 10px;
    margin-bottom: 24px;
  }}
  .toolbar button {{
    background: #0071e3;
    color: #fff;
    border: none;
    padding: 8px 18px;
    border-radius: 980px;
    font-weight: 600;
    cursor: pointer;
    font-size: 13px;
  }}
  .header {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    border-bottom: 2px solid #1d1d1f;
    padding-bottom: 14px;
    margin-bottom: 18px;
  }}
  .org-name {{ font-size: 18px; font-weight: 700; letter-spacing: -0.02em; }}
  .org-sub {{ color: #515154; font-size: 12px; margin-top: 2px; }}
  .badge {{
    display: inline-block;
    background: #eef4ff;
    color: #0051a8;
    border: 1px solid #b8d4ff;
    padding: 4px 10px;
    border-radius: 6px;
    font-weight: 700;
    font-size: 12px;
  }}
  h1 {{ font-size: 17px; margin: 0 0 4px 0; }}
  .legal-sub {{ color: #6e6e73; font-size: 11.5px; margin-bottom: 16px; }}
  .grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px 20px;
    background: #fafafa;
    border: 1px solid #e5e5ea;
    border-radius: 10px;
    padding: 14px 16px;
    margin-bottom: 18px;
  }}
  .field-label {{ font-size: 10.5px; text-transform: uppercase; color: #6e6e73; font-weight: 600; }}
  .field-val {{ font-size: 13px; font-weight: 600; color: #1d1d1f; }}
  .section {{ margin-bottom: 16px; }}
  .section h2 {{
    font-size: 12.5px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #0051a8;
    border-bottom: 1px solid #e5e5ea;
    padding-bottom: 4px;
    margin: 0 0 8px 0;
  }}
  .box {{
    border: 1px solid #e5e5ea;
    border-radius: 8px;
    padding: 10px 12px;
    background: #fff;
    min-height: 36px;
    white-space: pre-wrap;
  }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 12px; }}
  th, td {{ border: 1px solid #d2d2d7; padding: 7px 10px; text-align: left; }}
  th {{ background: #f5f5f7; font-weight: 600; }}
  .footer {{
    margin-top: 24px;
    padding-top: 12px;
    border-top: 1px solid #d2d2d7;
    display: flex;
    justify-content: space-between;
    font-size: 11.5px;
    color: #515154;
  }}
  @media print {{
    .toolbar {{ display: none !important; }}
    body {{ padding: 0; }}
  }}
</style>
</head>
<body>
  <div class="toolbar">
    <div><strong>{esc(case['case_id'])}</strong> — Printable Resident Written Summary (A4 / Save as PDF)</div>
    <button onclick="window.print()">Print / Save as PDF</button>
  </div>

  <div class="header">
    <div>
      <div class="org-name">Example Housing</div>
      <div class="org-sub">Housing Management &amp; Property Compliance Services</div>
    </div>
    <div style="text-align:right">
      <div class="badge">{esc(case['case_id'])}</div>
      <div class="org-sub" style="margin-top:4px">Date Issued: {esc(format_uk_date(today_iso()))}</div>
    </div>
  </div>

  <h1>{esc(doc_title)}</h1>
  <div class="legal-sub">{esc(legal_subtitle)}</div>

  <div class="grid">
    <div>
      <div class="field-label">Resident Name</div>
      <div class="field-val">{esc(case.get('tenant_name') or 'Resident')}</div>
    </div>
    <div>
      <div class="field-label">Property Key &amp; Address</div>
      <div class="field-val">{esc(case.get('prop_key') or '')} — {esc(case.get('property_address') or '')}, {esc(case.get('postcode') or '')}</div>
    </div>
    <div>
      <div class="field-label">Category &amp; Severity</div>
      <div class="field-val">{esc(case.get('category') or '')} ({esc(case.get('severity') or '')})</div>
    </div>
    <div>
      <div class="field-label">Date Reported &amp; Pyramid Ref</div>
      <div class="field-val">{esc(format_uk_date(case.get('reported_date')))} {(' | Ref: ' + esc(case.get('pyramid_ref'))) if case.get('pyramid_ref') else ''}</div>
    </div>
    <div>
      <div class="field-label">Assigned Officer</div>
      <div class="field-val">{esc(case.get('assigned_officer') or 'Housing Team')}</div>
    </div>
    <div>
      <div class="field-label">Assigned Contractor</div>
      <div class="field-val">{esc(case.get('contractor') or 'To be confirmed')}</div>
    </div>
  </div>

  <div class="section">
    <h2>1. Issue Reported &amp; Summary</h2>
    <div class="box"><strong>{esc(case.get('summary') or '')}</strong>\n{esc(case.get('description') or 'See case record.')}</div>
  </div>

  <div class="section">
    <h2>2. Investigation Findings &amp; Identified Root Cause</h2>
    <div class="box">{esc(case.get('root_cause') or 'Investigation findings recorded by inspecting officer.')}</div>
  </div>

  <div class="section">
    <h2>3. Schedule of Works / Remedial Actions</h2>
    <div class="box">{esc(case.get('findings_and_actions') or 'Remedial works scheduled with contractor.')}</div>
  </div>

  <div class="section">
    <h2>4. Statutory Timescales &amp; Target Dates</h2>
    <table>
      <thead>
        <tr>
          <th>Statutory Milestone</th>
          <th>Target Deadline</th>
          <th>Date Completed</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {milestones_rows}
      </tbody>
    </table>
  </div>

  <div class="section">
    <h2>5. Resident Support, Next Steps &amp; How to Contact Us</h2>
    <div class="box">{esc(case.get('tenant_remedy_learning') or 'If conditions worsen or you need any adjustments while works are carried out, please contact the Housing Office quoting reference ' + case['case_id'] + '.')}</div>
  </div>

  <div class="footer">
    <div>Example Housing | Reference: {esc(case['case_id'])}</div>
    <div>Generated by CaseWatch on {esc(format_uk_date(today_iso()))}</div>
  </div>
</body>
</html>"""

    # ---------- Multi-Sheet Excel Export ----------
    def export_to_excel(self, destination: str | Path | None = None) -> Path:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter

        cases = self.list_cases()
        summary = self.get_dashboard_summary()

        if destination is None:
            stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
            destination = EXPORT_DIR / f"CaseWatch_Board_Export_{stamp}.xlsx"
        dest_path = Path(destination)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        wb = Workbook()
        header_fill = PatternFill("solid", fgColor="1F2937")
        header_font = Font(bold=True, color="FFFFFF", name="Segoe UI", size=10)
        body_font = Font(name="Segoe UI", size=10)
        bold_font = Font(name="Segoe UI", size=10, bold=True)
        title_font = Font(name="Segoe UI", size=14, bold=True, color="111827")
        thin_side = Side(border_style="thin", color="E5E7EB")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        sla_fills = {
            "Overdue": PatternFill("solid", fgColor="FEE2E2"),
            "Completed Late": PatternFill("solid", fgColor="FEE2E2"),
            "Due Soon": PatternFill("solid", fgColor="FEF3C7"),
            "On Track": PatternFill("solid", fgColor="DBEAFE"),
            "Completed Within SLA": PatternFill("solid", fgColor="DCFCE7"),
        }

        def write_case_sheet(ws, rows_to_write: list[dict[str, Any]], sheet_title: str) -> None:
            ws.title = sheet_title
            headers = [
                "Case ID", "Record Type", "Category", "Severity", "Stage",
                "SLA Status", "Next Statutory Milestone", "Next Due Date",
                "Prop Key", "Property Address", "Postcode", "Scheme / Block",
                "Repeat Property?", "Tenant Name", "Vulnerability",
                "Reported Date", "Acknowledged", "Investigation Date",
                "Written Summary Sent", "Works Start Date", "Closed Date",
                "Assigned Officer", "Contractor", "Pyramid Ref",
                "Summary", "Root Cause", "Findings & Actions", "Outcome",
            ]
            ws.append(headers)
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=1, column=col_idx)
                c.fill = header_fill
                c.font = header_font
                c.alignment = Alignment(vertical="center", wrap_text=True)
            ws.row_dimensions[1].height = 26

            for row_idx, r in enumerate(rows_to_write, start=2):
                vals = [
                    r.get("case_id", ""),
                    r.get("record_type", ""),
                    r.get("category", ""),
                    r.get("severity", ""),
                    r.get("stage", ""),
                    r.get("sla_status", ""),
                    r.get("next_milestone", ""),
                    r.get("next_due_uk", ""),
                    r.get("prop_key", ""),
                    r.get("property_address", ""),
                    r.get("postcode", ""),
                    r.get("scheme_name", ""),
                    f"YES ({r.get('property_case_count')} cases)" if r.get("is_repeat_property") else "No",
                    r.get("tenant_name", ""),
                    r.get("vulnerability", ""),
                    format_uk_date(r.get("reported_date")),
                    format_uk_date(r.get("acknowledged_date")),
                    format_uk_date(r.get("investigation_date")),
                    format_uk_date(r.get("written_summary_date")),
                    format_uk_date(r.get("works_start_date")),
                    format_uk_date(r.get("closed_date")),
                    r.get("assigned_officer", ""),
                    r.get("contractor", ""),
                    r.get("pyramid_ref", ""),
                    r.get("summary", ""),
                    r.get("root_cause", ""),
                    r.get("findings_and_actions", ""),
                    r.get("outcome", ""),
                ]
                ws.append(vals)
                for col_idx in range(1, len(vals) + 1):
                    cell = ws.cell(row=row_idx, column=col_idx)
                    cell.font = body_font
                    cell.border = cell_border
                    cell.alignment = Alignment(vertical="top", wrap_text=col_idx >= 25)
                sla_cell = ws.cell(row=row_idx, column=6)
                if r.get("sla_status") in sla_fills:
                    sla_cell.fill = sla_fills[r["sla_status"]]

            widths = [
                15, 22, 34, 24, 24, 20, 26, 14, 12, 26, 11, 24,
                16, 22, 26, 13, 13, 15, 16, 14, 13, 20, 26, 16,
                38, 36, 40, 28,
            ]
            for idx, w in enumerate(widths, start=1):
                ws.column_dimensions[get_column_letter(idx)].width = w
            ws.freeze_panes = "A2"

        # Sheet 1: All Cases
        ws_all = wb.active
        write_case_sheet(ws_all, cases, "All Cases")

        # Sheet 2: Awaab's Law & Damp/Mould Register
        ws_hz = wb.create_sheet("Awaabs Law Register")
        write_case_sheet(
            ws_hz,
            [c for c in cases if c.get("record_type") == "Awaab's Law / Hazard"],
            "Awaabs Law Register",
        )

        # Sheet 3: Ombudsman Complaints Log
        ws_cp = wb.create_sheet("Complaints & ASB Log")
        write_case_sheet(
            ws_cp,
            [c for c in cases if c.get("record_type") != "Awaab's Law / Hazard"],
            "Complaints & ASB Log",
        )

        # Sheet 4: Repeat Property Watchlist
        ws_rep = wb.create_sheet("Repeat Property Watchlist")
        rep_headers = [
            "Prop Key", "Property Address", "Postcode", "Scheme / Block",
            "Total Cases", "Open Cases", "Awaab's Law Hazards",
            "Formal Complaints", "Latest Reported Date", "Linked Case IDs", "Categories",
        ]
        ws_rep.append(rep_headers)
        for col_idx in range(1, len(rep_headers) + 1):
            c = ws_rep.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
        for row_idx, rp in enumerate(summary["repeat_properties"], start=2):
            ws_rep.append([
                rp["prop_key"],
                rp["property_address"],
                rp["postcode"],
                rp["scheme_name"],
                rp["total_cases"],
                rp["open_cases"],
                rp["hazard_cases"],
                rp["complaint_cases"],
                format_uk_date(rp["latest_reported"]),
                ", ".join(rp["case_ids"]),
                "; ".join(rp["categories"]),
            ])
            for col_idx in range(1, len(rep_headers) + 1):
                c = ws_rep.cell(row=row_idx, column=col_idx)
                c.font = body_font
                c.border = cell_border
        for idx, w in enumerate([14, 28, 12, 26, 13, 13, 18, 18, 18, 30, 44], start=1):
            ws_rep.column_dimensions[get_column_letter(idx)].width = w
        ws_rep.freeze_panes = "A2"

        # Sheet 5: Board & TSM Summary
        ws_sum = wb.create_sheet("Board & TSM Summary")
        ws_sum["A1"] = "CaseWatch — Awaab's Law, Damp & Mould, and Complaints Summary"
        ws_sum["A1"].font = title_font
        ws_sum["A2"] = f"Generated {dt.datetime.now().strftime('%d/%m/%Y %H:%M')}"
        ws_sum["A2"].font = Font(name="Segoe UI", size=9, italic=True, color="6B7280")

        kpis = [
            ("Total Logged Cases", summary["total"]),
            ("Open Active Cases", summary["open"]),
            ("Open Awaab's Law / Hazard Cases", summary["hazards_open"]),
            ("Open Formal Complaints / ASB", summary["complaints_open"]),
            ("Overdue Statutory Deadlines", summary["overdue"]),
            ("Due Within 2 Working Days", summary["due_soon"]),
            ("Open Cases with Household Vulnerability", summary["vulnerable_open"]),
            ("Repeat Properties Flagged (2+ Cases)", summary["repeat_property_count"]),
            ("Statutory SLA Compliance Rate (%)", f"{summary['sla_compliance_pct']}%"),
        ]
        ws_sum["A4"] = "Board / Compliance Indicator"
        ws_sum["B4"] = "Value"
        ws_sum["A4"].fill = header_fill
        ws_sum["B4"].fill = header_fill
        ws_sum["A4"].font = header_font
        ws_sum["B4"].font = header_font
        for i, (label, val) in enumerate(kpis, start=5):
            ws_sum.cell(row=i, column=1, value=label).font = body_font
            ws_sum.cell(row=i, column=2, value=val).font = bold_font

        ws_sum.column_dimensions["A"].width = 42
        ws_sum.column_dimensions["B"].width = 18

        wb.save(dest_path)
        return dest_path
