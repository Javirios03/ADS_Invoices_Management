from __future__ import annotations

import base64
import io
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from itertools import product
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import pytesseract
from PIL import Image


def configure_tesseract(tesseract_cmd: str | Path | None = None) -> None:
    """Configure the local Tesseract binary used by pytesseract."""
    if tesseract_cmd is not None:
        pytesseract.pytesseract.tesseract_cmd = str(tesseract_cmd)


# Basic Structures
@dataclass
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def area(self) -> int:
        return self.w * self.h


def read_image(path: str | Path) -> np.ndarray:
    path = Path(path)
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"Could not read image: {path}")
    
    if len(img.shape) == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def crop_non_white(
    img: np.ndarray,
    threshold: int = 245,
    pad: int = 20,
) -> Tuple[np.ndarray, Box]:
    """
    Removes the large white area around the actual statement.
    This is important for cost reduction if an LLM fallback is used.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    mask = gray < threshold

    ys, xs = np.where(mask)
    if len(xs) == 0 or len(ys) == 0:
        raise ValueError("Could not find non-white content in image.")

    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(img.shape[1], int(xs.max()) + pad)
    y1 = min(img.shape[0], int(ys.max()) + pad)

    return img[y0:y1, x0:x1], Box(x0, y0, x1 - x0, y1 - y0)


def cluster_indices(indices: np.ndarray, max_gap: int = 2) -> List[int]:
    """
    Converts a list of close pixel indices into center points.
    Example: [10, 11, 12, 40, 41] -> [11, 40]
    """
    if len(indices) == 0:
        return []

    clusters = []
    start = prev = int(indices[0])

    for idx in indices[1:]:
        idx = int(idx)
        if idx - prev > max_gap:
            clusters.append(round((start + prev) / 2))
            start = idx
        prev = idx

    clusters.append(round((start + prev) / 2))
    return [int(c) for c in clusters]


def merge_close_values(values: List[int], max_dist: int = 4) -> List[int]:
    if not values:
        return []

    values = sorted(values)
    merged = [values[0]]

    for v in values[1:]:
        if abs(v - merged[-1]) <= max_dist:
            merged[-1] = round((merged[-1] + v) / 2)
        else:
            merged.append(v)

    return [int(v) for v in merged]

# Table Detection
def detect_table_boxes(content_img: np.ndarray) -> List[Box]:
    """
    Finds ruled tables in the cropped statement.
    For this telebirr layout, it should normally return:
    - Customer Info table
    - Account Summary table
    - Transaction Detail table
    """
    gray = cv2.cvtColor(content_img, cv2.COLOR_BGR2GRAY)

    # Threshold high enough to include black lines and green header areas.
    bw = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY_INV)[1]

    h_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT,
        (max(30, content_img.shape[1] // 30), 1),
    )
    v_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT,
        (1, max(15, content_img.shape[0] // 40)),
    )

    horizontal = cv2.morphologyEx(bw, cv2.MORPH_OPEN, h_kernel, iterations=1)
    vertical = cv2.morphologyEx(bw, cv2.MORPH_OPEN, v_kernel, iterations=1)

    lines = cv2.bitwise_or(horizontal, vertical)
    lines = cv2.dilate(lines, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes: List[Box] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)

        if w < 100 or h < 30:
            continue

        area = w * h
        if area < 10_000:
            continue

        boxes.append(Box(x, y, w, h))

    boxes = sorted(boxes, key=lambda b: b.area, reverse=True)
    return boxes


def find_grid_lines(table_img: np.ndarray) -> Tuple[List[int], List[int]]:
    """
    Finds vertical and horizontal grid lines inside a table.
    Uses a low threshold to focus on black ruling lines and avoid treating
    the green header background as a line.
    """
    h, w = table_img.shape[:2]
    gray = cv2.cvtColor(table_img, cv2.COLOR_BGR2GRAY)

    # Low threshold: mostly black/dark lines and text.
    bw = cv2.threshold(gray, 100, 255, cv2.THRESH_BINARY_INV)[1]

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(25, w // 25), 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(10, h // 20)))

    horizontal = cv2.morphologyEx(bw, cv2.MORPH_OPEN, h_kernel, iterations=1)
    vertical = cv2.morphologyEx(bw, cv2.MORPH_OPEN, v_kernel, iterations=1)

    y_counts = np.count_nonzero(horizontal, axis=1)
    x_counts = np.count_nonzero(vertical, axis=0)

    y_threshold = max(20, int(y_counts.max() * 0.45))
    x_threshold = max(10, int(x_counts.max() * 0.45))

    y_lines = cluster_indices(np.where(y_counts >= y_threshold)[0])
    x_lines = cluster_indices(np.where(x_counts >= x_threshold)[0])

    y_lines = merge_close_values(y_lines)
    x_lines = merge_close_values(x_lines)

    return x_lines, y_lines


def data_row_intervals(y_lines: List[int]) -> List[Tuple[int, int]]:
    """
    Returns intervals between horizontal grid lines, skipping the green header.

    In many images, the top green header's upper border is not detected,
    so the first detected line is already the bottom of the header.
    In other images, the top border may be detected. This function handles both.
    """
    if len(y_lines) < 2:
        return []

    # If first line is very near the top, assume interval y[0]-y[1] is header.
    start_idx = 1 if y_lines[0] < 8 else 0

    intervals = []
    for i in range(start_idx, len(y_lines) - 1):
        y1, y2 = y_lines[i], y_lines[i + 1]
        if y2 - y1 >= 12:
            intervals.append((y1, y2))

    return intervals


def crop_cell(
    table_img: np.ndarray,
    x1: int,
    x2: int,
    y1: int,
    y2: int,
    margin_left: int = 3,
    margin_right: int = 3,
    margin_top: int = 3,
    margin_bottom: int = 3,
) -> np.ndarray:
    h, w = table_img.shape[:2]

    xx1 = max(0, x1 + margin_left)
    xx2 = min(w, x2 - margin_right)
    yy1 = max(0, y1 + margin_top)
    yy2 = min(h, y2 - margin_bottom)

    return table_img[yy1:yy2, xx1:xx2]

# OCR
def prepare_cell_for_ocr(cell: np.ndarray, scale: int = 5) -> np.ndarray:
    if cell is None or cell.size == 0:
        raise ValueError("Empty cell image cannot be processed for OCR.")

    gray = cv2.cvtColor(cell, cv2.COLOR_BGR2GRAY)

    gray = cv2.resize(
        gray,
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_LANCZOS4,
    )

    gray = cv2.fastNlMeansDenoising(gray, h=10)

    # Sharpen
    blur = cv2.GaussianBlur(gray, (0, 0), sigmaX=1.0)
    gray = cv2.addWeighted(gray, 1.6, blur, -0.6, 0)

    # Otsu binarization.
    processed = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        10
    )

    processed = cv2.copyMakeBorder(
        processed,
        20,
        20,
        20,
        20,
        cv2.BORDER_CONSTANT,
        value=255,
    )

    return processed


def ocr_cell(cell: np.ndarray, kind: str = "text") -> str:
    processed = prepare_cell_for_ocr(cell)

    if kind == "receipt":
        config = (
            "--oem 1 --psm 7 "
            "-c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        )
    elif kind == "amount":
        config = (
            "--oem 1 --psm 7 "
            "-c tessedit_char_whitelist=-+0123456789. "
            "-c preserve_interword_spaces=1"
        )
    elif kind == "date_time":
        # Date and time may be stacked in two lines so use psm 6 (block of text) instead of 7 (single line).
        config = (
            "--oem 1 --psm 6 "
            "-c tessedit_char_whitelist=0123456789-/: "
        )
    elif kind == "entry":
        config = (
            "--oem 1 --psm 7 "
            "-c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        )
    elif kind == "transaction_type":
        config = "--oem 1 --psm 6"
    elif kind == "remark":
        config = "--oem 1 --psm 6"
    elif kind == "multiline":
        config = "--oem 1 --psm 6"
    else:
        config = "--oem 1 --psm 7"

    text = pytesseract.image_to_string(processed, config=config)
    text = text.replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text

# Normalization
def normalize_label(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_receipt(text: str) -> str:
    text = text.upper()
    text = re.sub(r"[^A-Z0-9]", "", text)
    return text


def normalize_amount(text: str, column: Optional[str] = None) -> Optional[str]:
    """
    Returns a normalized decimal string, e.g. "-48368.00".
    Keeps amounts as strings to avoid float precision issues.
    """
    if not text:
        return None

    raw_original = str(text).strip()

    if not raw_original:
        return None

    raw = raw_original
    raw = raw.replace("ETB", "").replace("etb", "")
    raw = raw.replace(",", "")
    raw = raw.replace("O", "0").replace("o", "0")
    raw = raw.replace("—", "-").replace("–", "-").replace("−", "-")

    had_decimal = "." in raw

    raw = re.sub(r"[^0-9+\-.]", "", raw)

    if raw in {"", "-", "+", ".", "-.", "+."}:
        return None

    matches = re.findall(r"[+-]?\d+(?:\.\d+)?", raw)
    if not matches:
        return None

    def amount_match_score(item: tuple[int, str]) -> tuple[bool, int, int]:
        index, value = item
        digit_count = len(re.sub(r"\D", "", value))
        return "." in value, digit_count, index

    token = max(enumerate(matches), key=amount_match_score)[1]

    try:
        value = Decimal(token)
    except InvalidOperation:
        return None

    # Charge-specific OCR repair:
    # -900 -> -9.00
    # -1500 -> -15.00
    # -600 -> -6.00
    if column == "charge" and not had_decimal and abs(value) >= Decimal("100"):
        value = value / Decimal("100")

    return f"{value:.2f}"


def normalize_int(text: str) -> Optional[int]:
    text = text.replace("O", "0").replace("o", "0")
    match = re.search(r"\d+", text)
    if not match:
        return None
    return int(match.group(0))


def normalize_date(text: str) -> Optional[str]:
    text = text.replace("/", "-")
    match = re.search(r"\b(\d{2}-\d{2}-\d{4})\b", text)
    if not match:
        return None

    candidate = match.group(1)
    try:
        datetime.strptime(candidate, "%d-%m-%Y")
    except ValueError:
        return None

    return candidate


# def normalize_time(text: str) -> Optional[str]:
#     match = re.search(r"\b(\d{1,2}:\d{2})\b", text)
#     if not match:
#         return None

#     hh_mm = match.group(1)
#     h, m = hh_mm.split(":")
#     try:
#         h_int = int(h)
#         m_int = int(m)
#     except ValueError:
#         return None

#     if not (0 <= h_int <= 23 and 0 <= m_int <= 59):
#         return None

#     return f"{h_int:02d}:{m_int:02d}"

def extract_time_only(text: str) -> Optional[str]:
    if not text:
        return None

    text = str(text).replace(".", ":")
    text = re.sub(r"\s+", " ", text).strip()

    m = re.search(r"\b([01]?\d|2[0-3])\s*:\s*([0-5]\d)\b", text)
    if not m:
        m = re.search(r"\b([01]?\d|2[0-3])\s+([0-5]\d)\b", text)
    if not m and len(re.sub(r"\D", "", text)) <= 4:
        m = re.search(r"\b([01]?\d|2[0-3])([0-5]\d)\b", text)

    if not m:
        return None

    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def date_part(value: Optional[str]) -> Optional[str]:
    if not value:
        return None

    m = re.match(r"(\d{2}-\d{2}-\d{4})", value)
    return m.group(1) if m else None


def repair_missing_transaction_datetimes(transactions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Repairs missing transaction datetime when:
    - current row has no parsed date,
    - raw OCR contains a time,
    - previous and next rows have the same date.
    """
    transactions = [dict(tx) for tx in transactions]

    for i, tx in enumerate(transactions):
        if tx.get("date"):
            continue

        raw_date = tx.get("_raw", {}).get("date", "")
        time_only = extract_time_only(raw_date)

        if not time_only:
            continue

        prev_date = date_part(transactions[i - 1].get("date")) if i > 0 else None
        next_date = date_part(transactions[i + 1].get("date")) if i + 1 < len(transactions) else None

        if prev_date and next_date and prev_date == next_date:
            tx["date"] = f"{prev_date} {time_only}"
            tx["_date_repair"] = "repaired_from_neighbor_rows"

    return transactions

def normalize_transaction_datetime(text: str) -> Optional[str]:
    """
    Robustly normalizes the Date column.

    Output:
        DD-MM-YYYY HH:MM
    """
    if not text:
        return None

    text = str(text)
    text = text.replace("/", "-")
    text = text.replace(".", ":")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(\d{4})(?=([01]?\d|2[0-3])\s*:)", r"\1 ", text)

    date_match = re.search(r"\b(\d{1,2})-(\d{1,2})-(\d{4})\b", text)
    if not date_match:
        return None

    day = int(date_match.group(1))
    month = int(date_match.group(2))
    year = int(date_match.group(3))

    try:
        date_obj = datetime(year, month, day)
    except ValueError:
        return None

    tail = text[date_match.end():]

    # Normal case: 17:11
    time_match = re.search(r"\b([01]?\d|2[0-3])\s*:\s*([0-5]\d)\b", tail)

    # OCR case: 17 11
    if not time_match:
        time_match = re.search(r"\b([01]?\d|2[0-3])\s+([0-5]\d)\b", tail)

    # OCR case: 1711
    if not time_match:
        time_match = re.search(r"\b([01]?\d|2[0-3])([0-5]\d)\b", tail)

    if not time_match:
        invalid_time_match = re.search(r"\b(\d{2})\s*:\s*([0-5]\d)\b", tail)
        if not invalid_time_match:
            return None

        hour_text = invalid_time_match.group(1)
        # OCR sometimes reads a leading 1 as 4 in small table text.
        if not hour_text.startswith("4"):
            return None

        repaired_hour = int(f"1{hour_text[1]}")
        if not (0 <= repaired_hour <= 23):
            return None

        minute = int(invalid_time_match.group(2))
        return f"{date_obj.strftime('%d-%m-%Y')} {repaired_hour:02d}:{minute:02d}"

    hour = int(time_match.group(1))
    minute = int(time_match.group(2))

    return f"{date_obj.strftime('%d-%m-%Y')} {hour:02d}:{minute:02d}"

def closest_choice(text: str, choices: list[str], min_score: float = 0.55) -> Optional[str]:
    if not text:
        return None

    clean = normalize_label(text)

    best_choice = None
    best_score = 0.0

    for choice in choices:
        score = SequenceMatcher(None, clean, normalize_label(choice)).ratio()
        if score > best_score:
            best_score = score
            best_choice = choice

    if best_score >= min_score:
        return best_choice

    return None

def normalize_entry(text: str) -> Optional[str]:
    if not text:
        return None

    clean = normalize_label(text)

    if "debit" in clean or "debited" in clean:
        return "Debited"
    if "credit" in clean or "credited" in clean:
        return "Credited"
    
    return closest_choice(text, ["Debited", "Credited"], min_score=0.5)

ALLOWED_TRANSACTION_TYPES = [
    "Transfer Money",
    "Transfer to Bank",
    "Deposit Cash",
    "Fuel Payment Without Subsidy",
    "other",
]

def normalize_transaction_type(text: str) -> Optional[str]:
    if not text:
        return None

    clean = normalize_label(text)

    if "transfer" in clean and "bank" in clean:
        return "Transfer to Bank"

    if "transfer" in clean and ("money" in clean or "woney" in clean):
        return "Transfer Money"

    if "deposit" in clean and "cash" in clean:
        return "Deposit Cash"

    if "fuel" in clean and "payment" in clean:
        return "Fuel Payment Without Subsidy"

    if clean == "other":
        return "other"

    return closest_choice(text, ALLOWED_TRANSACTION_TYPES, min_score=0.55)


# Key-Value Table Extraction
def extract_key_value_table(table_img: np.ndarray) -> Dict[str, str]:
    x_lines, y_lines = find_grid_lines(table_img)
    rows = data_row_intervals(y_lines)

    if len(x_lines) < 3:
        raise ValueError("Could not detect two-column key-value table.")

    # Usually: left border, label/value separator, right border.
    x_left = x_lines[0]
    x_mid = x_lines[1]
    x_right = x_lines[-1]

    result: Dict[str, str] = {}

    for y1, y2 in rows:
        label_cell = crop_cell(table_img, x_left, x_mid, y1, y2)
        value_cell = crop_cell(table_img, x_mid, x_right, y1, y2)

        label = ocr_cell(label_cell, kind="multiline")
        value = ocr_cell(value_cell, kind="multiline")

        if label:
            result[label] = value

    return result


def parse_customer_info(kv: Dict[str, str]) -> Dict[str, Any]:
    out = {
        "customer_name": None,
        "customer_telebirr_number": None,
    }

    for label, value in kv.items():
        key = normalize_label(label)

        if "customer name" in key:
            out["customer_name"] = re.sub(r"\s+", " ", value).strip()

        elif "customer telebirr number" in key or "telebirr number" in key:
            out["customer_telebirr_number"] = re.sub(r"\D", "", value)

    return out


def parse_account_summary(kv: Dict[str, str]) -> Dict[str, Any]:
    out = {
        "transaction_start_date": None,
        "transaction_end_date": None,
        "number_of_transactions": None,
        "total_balance_credited": None,
        "total_balance_debited": None,
        "currency": "ETB",
    }

    for label, value in kv.items():
        key = normalize_label(label)

        if "transaction start date" in key:
            out["transaction_start_date"] = normalize_date(value)

        elif "transaction end date" in key:
            out["transaction_end_date"] = normalize_date(value)

        elif "number of transaction" in key:
            out["number_of_transactions"] = normalize_int(value)

        elif "total balance credited" in key:
            out["total_balance_credited"] = normalize_amount(value)

        elif "total balance debited" in key:
            out["total_balance_debited"] = normalize_amount(value)

    return out


# Transaction Table
TRANSACTION_COLUMNS = [
    "receipt_no",
    "date",
    "transaction_type",
    "transaction_amount",
    "charge",
    "total_amount",
    "entry",
    "remark",
]


def extract_transaction_table(table_img: np.ndarray) -> List[Dict[str, Any]]:
    x_lines, y_lines = find_grid_lines(table_img)
    rows = data_row_intervals(y_lines)

    if len(x_lines) < 9:
        raise ValueError(
            f"Expected at least 9 vertical grid lines for 8 columns, found {len(x_lines)}."
        )

    x_lines = x_lines[:9]

    row_heights = sorted(y2 - y1 for y1, y2 in rows)
    median_row_height = row_heights[len(row_heights) // 2] if row_heights else 0
    max_row_height = max(80, median_row_height * 2)

    transactions: List[Dict[str, Any]] = []

    for y1, y2 in rows:
        if y2 - y1 > max_row_height:
            continue

        raw: Dict[str, str] = {}

        for col_idx, col_name in enumerate(TRANSACTION_COLUMNS):
            x1 = x_lines[col_idx]
            x2 = x_lines[col_idx + 1]

            if col_name in {"transaction_amount", "charge", "total_amount"}:
                amount_margins = (
                    (3, 3, 3, 3)
                    if col_name == "transaction_amount"
                    else (0, 2, 2, 2)
                )
                cell = crop_cell(
                    table_img,
                    x1,
                    x2,
                    y1,
                    y2,
                    margin_left=amount_margins[0],
                    margin_right=amount_margins[1],
                    margin_top=amount_margins[2],
                    margin_bottom=amount_margins[3],
                )
                raw[col_name] = ocr_cell(cell, kind="amount")

            else:
                cell = crop_cell(table_img, x1, x2, y1, y2)

                if col_name == "receipt_no":
                    raw[col_name] = ocr_cell(cell, kind="receipt")

                elif col_name == "date":
                    raw[col_name] = ocr_cell(cell, kind="date_time")

                elif col_name == "entry":
                    raw[col_name] = ocr_cell(cell, kind="entry")

                elif col_name == "transaction_type":
                    raw[col_name] = ocr_cell(cell, kind="transaction_type")

                elif col_name == "remark":
                    raw[col_name] = ocr_cell(cell, kind="remark")

                else:
                    raw[col_name] = ocr_cell(cell, kind="text")

        receipt = normalize_receipt(raw.get("receipt_no", ""))
        time_only = extract_time_only(raw.get("date", ""))
        has_continuation_text = any(
            raw.get(col, "").strip()
            for col in ["transaction_type", "remark"]
        )

        parsed_date = normalize_transaction_datetime(raw.get("date", ""))

        if (
            transactions
            and len(receipt) < 6
            and parsed_date is None
            and (time_only or has_continuation_text)
        ):
            previous = transactions[-1]
            previous_raw = previous.setdefault("_raw", {})
            previous_raw["_continuation"] = raw

            previous_date = previous.get("date")
            previous_date_only = date_part(previous_date)
            if previous_date_only is None:
                previous_date_only = normalize_date(previous_raw.get("date", ""))

            if previous_date_only and not previous.get("date"):
                previous["date"] = f"{previous_date_only} {time_only}"
                previous["_date_repair"] = "merged_from_continuation_row"

            continuation_type = raw.get("transaction_type", "").strip()
            if continuation_type:
                combined_type = " ".join(
                    part
                    for part in [
                        previous_raw.get("transaction_type", "").strip(),
                        continuation_type,
                    ]
                    if part
                )
                previous_raw["transaction_type"] = combined_type
                previous["transaction_type"] = (
                    normalize_transaction_type(combined_type)
                    or previous.get("transaction_type")
                )

            continuation_remark = raw.get("remark", "").strip()
            if continuation_remark:
                combined_remark = " ".join(
                    part
                    for part in [
                        previous_raw.get("remark", "").strip(),
                        continuation_remark,
                    ]
                    if part
                )
                previous_raw["remark"] = combined_remark
                previous["remark"] = combined_remark

            continue

        date_raw = raw.get("date", "")

        row = {
            "receipt_no": normalize_receipt(raw.get("receipt_no", "")),
            "date": normalize_transaction_datetime(date_raw),
            "transaction_type": normalize_transaction_type(raw.get("transaction_type", "")),
            "transaction_amount": normalize_amount(
                raw.get("transaction_amount", ""),
                column="transaction_amount",
            ),
            "charge": normalize_amount(
                raw.get("charge", ""),
                column="charge",
            ),
            "total_amount": normalize_amount(
                raw.get("total_amount", ""),
                column="total_amount",
            ),
            "entry": normalize_entry(raw.get("entry", "")),
            "remark": raw.get("remark", "").strip(),
            "_raw": raw,
        }

        row = repair_transaction_amounts(row)

        if any(v for k, v in row.items() if k != "_raw"):
            transactions.append(row)

    transactions = repair_missing_transaction_datetimes(transactions)
    return transactions


# Validation
def as_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None
    

MONEY_Q = Decimal("0.01")


def money_str(value: Decimal) -> str:
    return f"{value.quantize(MONEY_Q):.2f}"


def amount_to_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None

    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def amounts_equal(a: Decimal, b: Decimal) -> bool:
    return a.quantize(MONEY_Q) == b.quantize(MONEY_Q)


def sign_penalty(value: Decimal, column: str, entry: Optional[str]) -> float:
    """
    Penalizes values whose sign is unlikely for the row direction.
    """
    if value == 0:
        return 0.0

    if entry == "Debited":
        if column in {"transaction_amount", "charge", "total_amount"} and value > 0:
            return 2.0

    if entry == "Credited":
        if column in {"transaction_amount", "total_amount"} and value < 0:
            return 2.0

    return 0.0


def add_candidate(
    candidates: List[tuple[Decimal, float, str]],
    value: Decimal,
    penalty: float,
    label: str,
) -> None:
    value = value.quantize(MONEY_Q)

    for existing_value, _, _ in candidates:
        if existing_value == value:
            return

    candidates.append((value, penalty, label))


def amount_candidates(value: Any, column: str, entry: Optional[str]) -> List[tuple[Decimal, float, str]]:
    """
    Generates plausible OCR corrections for a monetary value.

    Examples:
      6.00      -> 6.00, -6.00
      -109350   -> -109350.00, -1093.50, 1093.50
      -900      -> -900.00, -9.00
    """
    base = amount_to_decimal(value)
    if base is None:
        return []

    candidates: List[tuple[Decimal, float, str]] = []

    add_candidate(candidates, base, 0.0, "as_read")

    if base != 0:
        add_candidate(candidates, -base, 0.8, "sign_flip")

    # Charge OCR often loses decimal point:
    # -900 -> -9.00
    # -1500 -> -15.00
    if column == "charge" and abs(base) >= Decimal("100"):
        shifted = base / Decimal("100")
        add_candidate(candidates, shifted, 0.4, "charge_decimal_shift_2")
        add_candidate(candidates, -shifted, 0.9, "charge_decimal_shift_2_and_sign_flip")

    # Total amount can also lose decimal point:
    # -109350.00 -> -1093.50
    if column == "total_amount" and abs(base) >= Decimal("10000"):
        shifted = base / Decimal("100")
        add_candidate(candidates, shifted, 0.5, "total_decimal_shift_2")
        add_candidate(candidates, -shifted, 1.0, "total_decimal_shift_2_and_sign_flip")

    # Transaction amount less commonly loses decimal point, but allow it for very large values.
    if column == "transaction_amount" and abs(base) >= Decimal("1000000"):
        shifted = base / Decimal("100")
        add_candidate(candidates, shifted, 0.8, "transaction_decimal_shift_2")
        add_candidate(candidates, -shifted, 1.2, "transaction_decimal_shift_2_and_sign_flip")

    # Add sign plausibility penalty.
    candidates = [
        (
            candidate_value,
            penalty + sign_penalty(candidate_value, column, entry),
            label,
        )
        for candidate_value, penalty, label in candidates
    ]

    return candidates


def repair_transaction_amounts(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Repairs OCR amount errors by searching for the most plausible combination
    satisfying:

        transaction_amount + charge = total_amount

    This can fix combined errors such as:
      charge = 6.00 and total = -109350.00
      -> charge = -6.00 and total = -1093.50
    """
    row = dict(row)
    repairs = []

    entry = row.get("entry")

    amount_cands = amount_candidates(row.get("transaction_amount"), "transaction_amount", entry)
    charge_cands = amount_candidates(row.get("charge"), "charge", entry)
    total_cands = amount_candidates(row.get("total_amount"), "total_amount", entry)

    if not amount_cands or not charge_cands or not total_cands:
        row["_amount_repairs"] = repairs
        return row

    best = None

    for amount_candidate, charge_candidate, total_candidate in product(
        amount_cands,
        charge_cands,
        total_cands,
    ):
        amount_value, amount_penalty, amount_label = amount_candidate
        charge_value, charge_penalty, charge_label = charge_candidate
        total_value, total_penalty, total_label = total_candidate

        if not amounts_equal(amount_value + charge_value, total_value):
            continue

        score = amount_penalty + charge_penalty + total_penalty

        if best is None or score < best["score"]:
            best = {
                "score": score,
                "transaction_amount": amount_value,
                "charge": charge_value,
                "total_amount": total_value,
                "labels": {
                    "transaction_amount": amount_label,
                    "charge": charge_label,
                    "total_amount": total_label,
                },
            }

    if best is None:
        row["_amount_repairs"] = repairs
        return row

    original_amount = amount_to_decimal(row.get("transaction_amount"))
    original_charge = amount_to_decimal(row.get("charge"))
    original_total = amount_to_decimal(row.get("total_amount"))

    if original_amount != best["transaction_amount"]:
        row["transaction_amount"] = money_str(best["transaction_amount"])
        repairs.append(f"transaction_amount:{best['labels']['transaction_amount']}")

    if original_charge != best["charge"]:
        row["charge"] = money_str(best["charge"])
        repairs.append(f"charge:{best['labels']['charge']}")

    if original_total != best["total_amount"]:
        row["total_amount"] = money_str(best["total_amount"])
        repairs.append(f"total_amount:{best['labels']['total_amount']}")

    row["_amount_repairs"] = repairs
    return row
    

def parse_transaction_datetime(value: str) -> Optional[datetime]:
    """
    Parses transaction date stored as:
        DD-MM-YYYY HH:MM
    """
    if not value:
        return None

    try:
        return datetime.strptime(value, "%d-%m-%Y %H:%M")
    except ValueError:
        return None


def validate_document(doc: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

    summary = doc.get("account_summary", {})
    transactions = doc.get("transaction_detail", [])

    expected_n = summary.get("number_of_transactions")
    if expected_n is not None and len(transactions) != expected_n:
        errors.append(
            f"Row count mismatch: summary says {expected_n}, extracted {len(transactions)}."
        )

    start_date = summary.get("transaction_start_date")
    end_date = summary.get("transaction_end_date")

    start_dt = None
    end_dt = None

    if start_date:
        start_dt = datetime.strptime(start_date, "%d-%m-%Y")
    if end_date:
        end_dt = datetime.strptime(end_date, "%d-%m-%Y")

    sum_debited = Decimal("0.00")
    sum_credited = Decimal("0.00")

    for idx, tx in enumerate(transactions, start=1):
        receipt = tx.get("receipt_no")
        date = tx.get("date")
        tx_datetime = parse_transaction_datetime(date) if date else None
        amount = as_decimal(tx.get("transaction_amount"))
        charge = as_decimal(tx.get("charge"))
        total = as_decimal(tx.get("total_amount"))
        entry = tx.get("entry")
        remark = tx.get("remark")

        if not receipt:
            errors.append(f"Row {idx}: missing receipt_no.")

        if not date or tx_datetime is None:
            errors.append(f"Row {idx}: missing or invalid date datetime.")
        else:
            tx_date_only = tx_datetime.replace(hour=0, minute=0, second=0, microsecond=0)

            if start_dt and tx_date_only < start_dt:
                errors.append(f"Row {idx}: date {date} before statement start date.")

            if end_dt and tx_date_only > end_dt:
                errors.append(f"Row {idx}: date {date} after statement end date.")

        if amount is None:
            errors.append(f"Row {idx}: invalid transaction_amount.")

        if charge is None:
            errors.append(f"Row {idx}: invalid charge.")

        if total is None:
            errors.append(f"Row {idx}: invalid total_amount.")

        if amount is not None and charge is not None and total is not None:
            if not amounts_equal(amount + charge, total):
                errors.append(
                    f"Row {idx}: transaction_amount + charge != total_amount "
                    f"({amount} + {charge} != {total})."
                )

        if entry not in {"Debited", "Credited"}:
            errors.append(f"Row {idx}: invalid entry value: {entry!r}.")

        if not remark:
            warnings.append(f"Row {idx}: empty remark.")

        if total is not None:
            if entry == "Debited":
                sum_debited += total
            elif entry == "Credited":
                sum_credited += total

    summary_debited = as_decimal(summary.get("total_balance_debited"))
    summary_credited = as_decimal(summary.get("total_balance_credited"))

    if summary_debited is not None and sum_debited != summary_debited:
        errors.append(
            f"Debited total mismatch: rows sum to {sum_debited}, "
            f"summary says {summary_debited}."
        )

    if summary_credited is not None and sum_credited != summary_credited:
        errors.append(
            f"Credited total mismatch: rows sum to {sum_credited}, "
            f"summary says {summary_credited}."
        )

    return {
        "row_count_matches_summary": expected_n is None or len(transactions) == expected_n,
        "transaction_totals_match": not any(
            "transaction_amount + charge" in e for e in errors
        ),
        "debited_total_matches_summary": summary_debited is None or sum_debited == summary_debited,
        "credited_total_matches_summary": summary_credited is None or sum_credited == summary_credited,
        "requires_manual_review": len(errors) > 0,
        "errors": errors,
        "warnings": warnings,
    }


# LLM Fallback
def image_to_base64_png(img: np.ndarray) -> str:
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)

    buffer = io.BytesIO()
    pil.save(buffer, format="PNG")

    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def extract_json_from_text(text: str) -> Dict[str, Any]:
    """
    Extracts JSON even if the model accidentally surrounds it with text.
    """
    text = text.strip()

    if text.startswith("{") and text.endswith("}"):
        return json.loads(text)

    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("No JSON object found in LLM response.")

    return json.loads(match.group(0))


def llm_correct_transaction_table(
    transaction_table_img: np.ndarray,
    partial_doc: Dict[str, Any],
    validation: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Optional fallback.
    Requires:
      pip install anthropic

    Environment variables:
      ANTHROPIC_API_KEY
      ANTHROPIC_MODEL

    Keep ANTHROPIC_MODEL configurable so you can choose the cheapest/most suitable
    vision model available in your account.
    """
    try:
        from anthropic import Anthropic
    except ImportError as e:
        raise RuntimeError("Install anthropic first: pip install anthropic") from e

    api_key = os.getenv("ANTHROPIC_API_KEY")
    model = os.getenv("ANTHROPIC_MODEL")

    if not api_key:
        raise RuntimeError("Missing ANTHROPIC_API_KEY.")
    if not model:
        raise RuntimeError("Missing ANTHROPIC_MODEL.")

    b64_img = image_to_base64_png(transaction_table_img)

    prompt = f"""
You are correcting OCR output from a telebirr transaction statement.

Return only valid JSON.

The OCR output failed validation.

Validation errors:
{json.dumps(validation.get("errors", []), ensure_ascii=False, indent=2)}

Current extracted JSON:
{json.dumps(partial_doc, ensure_ascii=False, indent=2)}

Use the attached cropped Transaction Detail table image to correct only the transaction_detail array.

Rules:
- Do not infer values that are not visible.
- If a cell is genuinely unreadable, use null.
- Preserve receipt numbers exactly.
- Preserve dates as DD-MM-YYYY HH:MM if possible, or null if not.
- Preserve amounts as strings with two decimals, e.g. "-266.00".
- Preserve entry as "Debited" or "Credited".
- Preserve remarks exactly.
- Return the full corrected document JSON with the same top-level structure.
"""

    client = Anthropic(api_key=api_key)

    response = client.messages.create(
        model=model,
        max_tokens=4000,
        temperature=0,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": b64_img,
                        },
                    },
                    {
                        "type": "text",
                        "text": prompt,
                    },
                ],
            }
        ],
    )

    text = response.content[0].text
    return extract_json_from_text(text)


# Extraction pipeline
def select_transaction_table_box(content_img: np.ndarray, boxes: List[Box]) -> Box:
    """
    Selects the Transaction Detail table by grid structure instead of just size.
    It looks for a table with at least 8 columns and the highest number of rows.
    """
    candidates = []

    for box in boxes:
        table_img = content_img[
            box.y : box.y + box.h,
            box.x : box.x + box.w,
        ]

        try:
            x_lines, y_lines = find_grid_lines(table_img)
            rows = data_row_intervals(y_lines)

            has_transaction_width = len(x_lines) >= 9
            row_count = len(rows)

            if has_transaction_width and row_count >= 1:
                candidates.append(
                    {
                        "box": box,
                        "x_line_count": len(x_lines),
                        "row_count": row_count,
                        "area": box.area,
                    }
                )

        except Exception:
            continue

    if not candidates:
        raise ValueError("Could not identify Transaction Detail table.")

    candidates = sorted(
        candidates,
        key=lambda c: (c["row_count"], c["area"]),
        reverse=True,
    )

    return candidates[0]["box"]


def crop_transaction_table(content_img: np.ndarray, transaction_box: Box) -> np.ndarray:
    """
    Crop the transaction table plus nearby detached continuation strips.

    Some statements split the final row across a white gap, leaving the
    continuation in a separate ruled strip below the main table.
    """
    extra_bottom = max(250, transaction_box.h // 5)
    y2 = min(content_img.shape[0], transaction_box.y + transaction_box.h + extra_bottom)

    return content_img[
        transaction_box.y : y2,
        transaction_box.x : transaction_box.x + transaction_box.w,
    ]

def extract_telebirr_statement(
    image_path: str | Path,
    use_llm_fallback: bool = False,
    return_artifacts: bool = True,
) -> tuple[dict, dict] | dict:
    """
    Extract a telebirr statement image into structured data.

    Returns the document and intermediate image artifacts when
    return_artifacts=True; otherwise returns only the document.
    """
    img = read_image(image_path)
    content_img, content_box = crop_non_white(img)

    boxes = detect_table_boxes(content_img)

    if len(boxes) < 3:
        raise ValueError(f"Expected at least 3 tables, found {len(boxes)}.")

    # Safer than choosing the largest table.
    transaction_box = select_transaction_table_box(content_img, boxes)

    other_boxes = [b for b in boxes if b is not transaction_box]
    other_boxes = sorted(other_boxes, key=lambda b: b.x)

    customer_box = other_boxes[0]
    account_box = other_boxes[-1]

    customer_img = content_img[
        customer_box.y : customer_box.y + customer_box.h,
        customer_box.x : customer_box.x + customer_box.w,
    ]

    account_img = content_img[
        account_box.y : account_box.y + account_box.h,
        account_box.x : account_box.x + account_box.w,
    ]

    transaction_img = crop_transaction_table(content_img, transaction_box)

    customer_kv = extract_key_value_table(customer_img)
    account_kv = extract_key_value_table(account_img)

    doc = {
        "source_file": str(image_path),
        "customer_info": parse_customer_info(customer_kv),
        "account_summary": parse_account_summary(account_kv),
        "transaction_detail": extract_transaction_table(transaction_img),
        "validation": {},
        "_debug": {
            "content_crop_box": {
                "x": content_box.x,
                "y": content_box.y,
                "w": content_box.w,
                "h": content_box.h,
            },
            "detected_tables": [
                {"x": b.x, "y": b.y, "w": b.w, "h": b.h, "area": b.area}
                for b in boxes
            ],
            "customer_kv_raw": customer_kv,
            "account_summary_kv_raw": account_kv,
        },
    }

    validation = validate_document(doc)
    doc["validation"] = validation

    if validation["requires_manual_review"] and use_llm_fallback:
        corrected = llm_correct_transaction_table(transaction_img, doc, validation)
        corrected["validation"] = validate_document(corrected)
        doc = corrected

    artifacts = {
        "original": img,
        "content_crop": content_img,
        "customer_table": customer_img,
        "account_summary_table": account_img,
        "transaction_table": transaction_img,
        "detected_boxes": boxes,
    }

    if return_artifacts:
        return doc, artifacts

    return doc


# Backwards-compatible name used by earlier notebook cells.
extract_telebirr_statement_notebook = extract_telebirr_statement
