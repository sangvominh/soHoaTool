import csv
import datetime
import json
import time
from pathlib import Path

DEFAULT_LOG_PATH = Path(__file__).resolve().parent / "stats_log.jsonl"
DEFAULT_PRICE_PER_CASE = 5500
BREAK_THRESHOLD_SEC = 20 * 60  # 20 minutes


class StatsManager:
    """Manages stats_log.jsonl, calculates productivity/earnings, counts folders, and exports CSV."""

    def __init__(self, log_path: Path | None = None):
        self.log_path = Path(log_path) if log_path else DEFAULT_LOG_PATH

    def record_batch(
        self,
        watch_dir: str,
        case_code: str,
        subfolder: str,
        files: int,
        ts: float | None = None,
    ) -> None:
        """Append 1 JSON line to stats_log.jsonl when moved_count > 0."""
        if files <= 0:
            return
        now = ts if ts is not None else time.time()
        date_str = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        entry = {
            "ts": round(now, 3),
            "date": date_str,
            "watch_dir": str(watch_dir),
            "case_code": str(case_code),
            "subfolder": str(subfolder),
            "files": int(files),
        }
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def load_entries(self, date_str: str | None = None) -> list[dict]:
        """Load all log entries, optionally filtered by YYYY-MM-DD date."""
        if not self.log_path.is_file():
            return []
        entries: list[dict] = []
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if date_str and obj.get("date") != date_str:
                        continue
                    entries.append(obj)
        except OSError:
            return []
        return entries

    @staticmethod
    def compute_active_seconds(timestamps: list[float], break_threshold: float = BREAK_THRESHOLD_SEC) -> float:
        """Sum intervals between consecutive timestamps, skipping breaks > 20 minutes."""
        if len(timestamps) < 2:
            return 0.0
        ts_sorted = sorted(timestamps)
        active = 0.0
        for i in range(1, len(ts_sorted)):
            delta = ts_sorted[i] - ts_sorted[i - 1]
            if 0 < delta <= break_threshold:
                active += delta
        return active

    def summarize_entries(self, entries: list[dict], price_per_case: int = DEFAULT_PRICE_PER_CASE) -> dict:
        """Compute unique cases, subfolders, files, earnings, and speed metrics for a list of entries."""
        unique_cases = set()
        unique_subfolders = set()
        total_files = 0
        timestamps = []
        for entry in entries:
            code = entry.get("case_code", "")
            sub = entry.get("subfolder")
            normalized_code = str(code).strip()
            if code:
                unique_cases.add(normalized_code)
            if sub:
                unique_subfolders.add((normalized_code, str(sub).strip()))
            total_files += int(entry.get("files", 0))
            if "ts" in entry:
                timestamps.append(float(entry["ts"]))

        num_cases = len(unique_cases)
        num_subfolders = len(unique_subfolders) if unique_subfolders else len(entries)
        earnings = num_cases * int(price_per_case)
        active_sec = self.compute_active_seconds(timestamps)
        active_hours = active_sec / 3600.0
        active_minutes = active_sec / 60.0

        if active_hours > 0 and num_cases > 0:
            cases_per_hour = num_cases / active_hours
            minutes_per_case = active_minutes / num_cases
            vnd_per_hour = earnings / active_hours
        else:
            cases_per_hour = 0.0
            minutes_per_case = 0.0
            vnd_per_hour = 0.0

        return {
            "cases": num_cases,
            "subfolders": num_subfolders,
            "files": total_files,
            "earnings": earnings,
            "active_minutes": active_minutes,
            "cases_per_hour": cases_per_hour,
            "minutes_per_case": minutes_per_case,
            "vnd_per_hour": vnd_per_hour,
        }

    def get_today_summary(self, price_per_case: int = DEFAULT_PRICE_PER_CASE) -> dict:
        today = datetime.date.today().strftime("%Y-%m-%d")
        entries = self.load_entries(date_str=today)
        summary = self.summarize_entries(entries, price_per_case=price_per_case)
        summary["date"] = today
        return summary

    def get_daily_history(self, price_per_case: int = DEFAULT_PRICE_PER_CASE) -> list[dict]:
        """Group all entries by date (newest first) and summarize each day."""
        all_entries = self.load_entries()
        by_date: dict[str, list[dict]] = {}
        for e in all_entries:
            d = str(e.get("date", "unknown"))
            by_date.setdefault(d, []).append(e)

        rows: list[dict] = []
        for d in sorted(by_date.keys(), reverse=True):
            s = self.summarize_entries(by_date[d], price_per_case=price_per_case)
            s["date"] = d
            rows.append(s)
        return rows

    @staticmethod
    def count_folders_in_watch_dir(watch_dir: str) -> dict:
        """Directly count 2-level case folders, subfolders, and files inside watch_dir."""
        result = {"case_folders": 0, "subfolders": 0, "files": 0}
        if not watch_dir:
            return result
        root = Path(watch_dir)
        if not root.is_dir():
            return result
        try:
            for case_dir in root.iterdir():
                if not case_dir.is_dir():
                    continue
                result["case_folders"] += 1
                for sub in case_dir.iterdir():
                    if sub.is_dir():
                        result["subfolders"] += 1
                        try:
                            result["files"] += sum(1 for f in sub.iterdir() if f.is_file())
                        except OSError:
                            pass
                    elif sub.is_file():
                        result["files"] += 1
        except OSError:
            pass
        return result

    def export_csv(self, csv_path: str, price_per_case: int = DEFAULT_PRICE_PER_CASE) -> bool:
        """Export daily history to UTF-8 BOM CSV file."""
        history = self.get_daily_history(price_per_case=price_per_case)
        try:
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Ngày",
                    "Số bộ hồ sơ",
                    "Số thư mục con",
                    "Tổng số file",
                    "Thời gian làm (phút)",
                    "Tốc độ (bộ/giờ)",
                    "Phút/bộ",
                    "Thu nhập (VNĐ)",
                    "VNĐ/giờ",
                ])
                for row in history:
                    writer.writerow([
                        row["date"],
                        row["cases"],
                        row["subfolders"],
                        row["files"],
                        f"{row['active_minutes']:.1f}",
                        f"{row['cases_per_hour']:.1f}",
                        f"{row['minutes_per_case']:.1f}",
                        row["earnings"],
                        f"{row['vnd_per_hour']:.0f}",
                    ])
            return True
        except OSError:
            return False


def format_vnd(amount: float | int) -> str:
    return f"{int(round(amount)):,}".replace(",", ".") + " đ"


def format_duration(minutes: float) -> str:
    total_min = int(round(max(0.0, minutes)))
    if total_min == 0:
        return "0p"
    hours, mins = divmod(total_min, 60)
    if hours > 0:
        return f"{hours}g {mins}p" if mins > 0 else f"{hours}g"
    return f"{mins}p"
