from __future__ import annotations

from typing import Any

import cv2
import matplotlib.pyplot as plt
import pandas as pd
from IPython.display import JSON, display


def show_image(img: Any, title: str | None = None, figsize: tuple[float, float] = (12, 8)) -> None:
    if img is None:
        print("Image not found.")
        return

    if len(img.shape) == 2:
        display_img = img
        cmap = "gray"
    else:
        display_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        cmap = None

    plt.figure(figsize=figsize)
    plt.imshow(display_img, cmap=cmap)
    if title:
        plt.title(title)
    plt.axis("off")
    plt.show()


def transactions_to_dataframe(doc: dict[str, Any]) -> pd.DataFrame:
    """Convert transaction_detail into a DataFrame without internal OCR fields."""
    rows = []

    for tx in doc.get("transaction_detail", []):
        row = {k: v for k, v in tx.items() if k != "_raw"}
        rows.append(row)

    df = pd.DataFrame(rows, dtype="object")

    for col in ["transaction_amount", "charge", "total_amount"]:
        if col in df.columns:
            df[col] = df[col].astype("string")

    return df


def show_validation(doc: dict[str, Any]) -> None:
    display(JSON(doc.get("validation", {})))
