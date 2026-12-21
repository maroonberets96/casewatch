"""
CaseWatch — Desktop application (pywebview + Edge WebView2)
Awaab's Law (Damp, Mould & Emergency Hazards), Housing Ombudsman Complaints,
and Repeat Property Pattern Detector for social housing teams.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import webview

from cases_store import (
    APP_ROOT,
    COMPLAINT_CATEGORIES,
    DATA_DIR,
    EXPORT_DIR,
    HAZARD_CATEGORIES,
    OUTCOMES,
    RECORD_TYPES,
    SEVERITIES,
    STAGES,
    VULNERABILITY_FLAGS,
    CaseStore,
    today_iso,
)


def _resource_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "ui"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / "ui"


class Api:
    """Exposed to JavaScript via window.pywebview.api.*"""

    def __init__(self, store: CaseStore) -> None:
        self._store = store
        self._window: webview.Window | None = None

    def attach_window(self, window: webview.Window) -> None:
        self._window = window

    def bootstrap(self) -> dict[str, Any]:
        return {
            "record_types": RECORD_TYPES,
            "hazard_categories": HAZARD_CATEGORIES,
            "complaint_categories": COMPLAINT_CATEGORIES,
            "severities": SEVERITIES,
            "stages": STAGES,
            "vulnerabilities": VULNERABILITY_FLAGS,
            "outcomes": OUTCOMES,
            "today": today_iso(),
            "app_root": str(APP_ROOT),
            "data_dir": str(DATA_DIR),
            "settings": self._store.get_settings(),
            "properties": self._store.get_properties(),
            "contractors": self._store.get_contractors(),
            "cases": self._store.list_cases(),
            "summary": self._store.get_dashboard_summary(),
        }

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        saved = self._store.save_settings(patch or {})
        return {"ok": True, "settings": saved}

    def create_case(self, payload: dict[str, Any]) -> dict[str, Any]:
        summary_text = (payload.get("summary") or "").strip()
        if not summary_text:
            return {"ok": False, "error": "Please enter a brief case summary."}
        created = self._store.create_case(payload)
        return {
            "ok": True,
            "case": created,
            "cases": self._store.list_cases(),
            "summary": self._store.get_dashboard_summary(),
        }

    def update_case(
        self,
        case_id: str,
        patch: dict[str, Any],
        note: str | None = None,
    ) -> dict[str, Any]:
        try:
            updated = self._store.update_case(case_id, patch, activity_note=note)
        except KeyError as exc:
            return {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "case": updated,
            "cases": self._store.list_cases(),
            "summary": self._store.get_dashboard_summary(),
        }

    def add_note(self, case_id: str, note: str) -> dict[str, Any]:
        try:
            updated = self._store.add_note(case_id, note)
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "case": updated,
            "cases": self._store.list_cases(),
            "summary": self._store.get_dashboard_summary(),
        }

    def delete_case(self, case_id: str) -> dict[str, Any]:
        ok = self._store.delete_case(case_id)
        return {
            "ok": ok,
            "cases": self._store.list_cases(),
            "summary": self._store.get_dashboard_summary(),
        }

    def open_statutory_letter(self, case_id: str) -> dict[str, Any]:
        try:
            html_doc = self._store.build_statutory_letter_html(case_id)
            webview.create_window(
                title=f"{case_id} — Statutory Resident Summary / Acknowledgement",
                html=html_doc,
                width=900,
                height=820,
                resizable=True,
            )
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def export_excel(self) -> dict[str, Any]:
        default_name = f"CaseWatch_Board_Export_{dt.date.today().strftime('%Y-%m-%d')}.xlsx"
        target_path: Path | None = None

        if self._window is not None:
            try:
                EXPORT_DIR.mkdir(parents=True, exist_ok=True)
                result = self._window.create_file_dialog(
                    webview.SAVE_DIALOG,
                    directory=str(EXPORT_DIR),
                    save_filename=default_name,
                    file_types=("Excel Workbook (*.xlsx)",),
                )
                if result:
                    chosen = result[0] if isinstance(result, (list, tuple)) else result
                    if chosen:
                        target_path = Path(str(chosen))
                        if target_path.suffix.lower() != ".xlsx":
                            target_path = target_path.with_suffix(".xlsx")
                else:
                    return {"ok": False, "cancelled": True}
            except Exception:
                target_path = EXPORT_DIR / default_name
        else:
            target_path = EXPORT_DIR / default_name

        try:
            saved = self._store.export_to_excel(target_path)
            return {"ok": True, "path": str(saved)}
        except PermissionError:
            return {
                "ok": False,
                "error": "Could not save the Excel file because it is currently open in Excel. Close it and try again.",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_data_folder(self) -> dict[str, Any]:
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(APP_ROOT))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(APP_ROOT)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


WINDOW_TITLE = "CaseWatch"
SINGLE_INSTANCE_MUTEX = "Local\\CaseWatch_SingleInstance_Mutex"
ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9


def _acquire_single_instance() -> int | None:
    if not sys.platform.startswith("win"):
        return 1
    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32
    handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
    last_err = kernel32.GetLastError()
    if last_err == ERROR_ALREADY_EXISTS:
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
        if handle:
            kernel32.CloseHandle(handle)
        return None
    return handle


def _enable_windows_dpi_awareness() -> None:
    if sys.platform.startswith("win"):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main() -> None:
    _enable_windows_dpi_awareness()
    mutex_handle = _acquire_single_instance()
    if mutex_handle is None:
        sys.exit(0)

    store = CaseStore()
    api = Api(store)
    index_html = _resource_dir() / "index.html"

    window = webview.create_window(
        title=WINDOW_TITLE,
        url=str(index_html),
        js_api=api,
        width=1420,
        height=880,
        min_size=(1080, 680),
        background_color="#000000",
        text_select=True,
    )
    api.attach_window(window)
    webview.start(debug=False, gui="edgechromium")


if __name__ == "__main__":
    main()
