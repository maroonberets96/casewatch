# CaseWatch

A Windows desktop register for UK social housing teams managing **Awaab's Law** damp, mould, and emergency hazards alongside **Housing Ombudsman** Stage 1 and Stage 2 formal complaints.

Built with Python (`pywebview` + Microsoft Edge WebView2) and vanilla HTML/CSS/JS. Works completely offline using local CSV files with automatic daily backups.

## Features

- **Statutory UK Working-Day SLA Engine** — Automatically calculates deadlines excluding weekends and England & Wales bank holidays (2025–2028):
  - **Awaab's Law Hazards (`CW-HZ-NNNN`)**:
    - *Emergency Hazards*: Investigate and make safe within **24 hours**.
    - *Significant Damp, Mould & HHSRS Hazards*: Investigate within **10 working days** → Issue written summary to resident within **3 working days** → Begin safety/preventative works within **5 working days**.
  - **Housing Ombudsman Complaints (`CW-CP-NNNN`)**:
    - *Acknowledgement*: Within **5 working days**.
    - *Stage 1 Written Response*: Within **10 working days** of acknowledgement.
    - *Stage 2 Final Response*: Within **20 working days** of escalation.
- **Repeat Property & Scheme Cluster Alerts** — Automatically flags any unit with 2+ logged cases and highlights scheme/block clusters so recurring damp, mould, or disrepair patterns are caught early.
- **Printable Statutory Resident Summaries** — One-click formatted A4 / Save-as-PDF statutory written summary and complaint acknowledgement letter from any case drawer.
- **Board & TSM Excel Export** — Generates a styled 5-sheet `.xlsx` workbook (*All Cases*, *Awaab's Law Register*, *Complaints & ASB Log*, *Repeat Property Watchlist*, and *Board & TSM Summary*).
- **Property & Contractor Autocomplete** — Loads optional `data\properties.csv` and `data\contractors.csv` files for fast lookup, and seeds sample cases on first launch so you can explore the interface immediately.

## Project Structure

```text
casewatch/
├── requirements.txt       # Python dependencies
├── README.md
└── source/
    ├── casewatch.py       # Desktop window, single-instance lock, and pywebview API
    ├── cases_store.py     # CSV storage, UK working-day SLA engine, letter & Excel export
    ├── CaseWatch.spec     # PyInstaller specification file
    ├── build_exe.bat      # PyInstaller build script for CaseWatch.exe
    └── ui/
        ├── index.html     # Application views, case drawer, and new-case modal
        ├── app.css        # Light and dark theme styles
        ├── app.js         # UI controller, filtering, charts, and drawer logic
        ├── icon.ico       # Application icon
        └── logo.png       # Application logo
```

## Quick Start (Running from Source)

Requires Python 3.10+ on Windows 10/11 (with Microsoft Edge WebView2 runtime, pre-installed on Windows 11).

```powershell
pip install -r requirements.txt
python source\casewatch.py
```

On first launch, CaseWatch creates `data\cases.csv` populated with sample demonstration cases (including a repeat-property alert) that you can edit or delete at any time.

## Building the `.exe`

Close any running instance of CaseWatch, then run:

```powershell
source\build_exe.bat
```

This builds `CaseWatch.exe` in the repository root using PyInstaller.

## Data Storage

All records are stored locally in folders next to the executable (or in the repository root when running from source) and are excluded from Git:

- `data\cases.csv` — All logged hazards and complaints (Excel-compatible UTF-8 CSV with audit trail)
- `data\properties.csv` — Optional property register (`Prop Key`, `Property`, `Postcode`) for autocomplete
- `data\contractors.csv` — Optional contractors list (`Company`, `Name`, `Phone`)
- `data\settings.json` — Appearance preference (`light`, `dark`, `system`)
- `backups\` — Automatic daily backups (`cases_YYYY-MM-DD.csv`, retained for 60 days)
- `exports\` — Exported multi-sheet Board & TSM Excel workbooks (`.xlsx`)

---

Designed & built by [Yafa Studio](https://yafastudio.com)
