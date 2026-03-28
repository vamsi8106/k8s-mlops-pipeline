import os
import pandas as pd


def export_data():
    # Read from the provided xlsx file
    xlsx_path = "data/diabetes.xlsx"
    if not os.path.exists(xlsx_path):
        raise FileNotFoundError(f"Please place your diabetes.xlsx file at: {xlsx_path}")

    try:
        df = pd.read_excel(xlsx_path, engine="openpyxl")
    except Exception:
        df = pd.read_csv(xlsx_path)

    os.makedirs("data", exist_ok=True)
    data_path = "data/diabetes.csv"
    df.to_csv(data_path, index=False)
    print(f"[Debug] Data creation done — {len(df)} rows saved to {data_path}")
    print(f"[Debug] Columns: {list(df.columns)}")


if __name__ == "__main__":
    export_data()
