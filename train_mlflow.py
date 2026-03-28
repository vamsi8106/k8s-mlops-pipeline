import os
import mlflow
import mlflow.sklearn
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score

# Columns: Pregnancies, Glucose, BloodPressure, SkinThickness,
#          Insulin, BMI, DiabetesPedigreeFunction, Age, Outcome
FEATURE_COLS = [
    "Pregnancies", "Glucose", "BloodPressure", "SkinThickness",
    "Insulin", "BMI", "DiabetesPedigreeFunction", "Age"
]
TARGET_COL = "Outcome"

if __name__ == "__main__":
    tracking_uri = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:8082")
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("Diabetes_RandomForest_v1")

    data_path = "data/diabetes.csv"
    if not os.path.exists(data_path):
        from export_data import export_data
        export_data()

    df = pd.read_csv(data_path)
    X = df[FEATURE_COLS]
    y = df[TARGET_COL]

    X_train, X_test, train_y, test_y = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    n_estimators = int(os.getenv("N_ESTIMATORS", 100))
    max_depth_env = os.getenv("MAX_DEPTH", "None")
    max_depth = None if max_depth_env == "None" else int(max_depth_env)

    with mlflow.start_run():
        model = RandomForestClassifier(
            n_estimators=n_estimators,
            max_depth=max_depth,
            random_state=42
        )
        model.fit(X_train, train_y)

        preds = model.predict(X_test)
        proba = model.predict_proba(X_test)[:, 1]

        accuracy = accuracy_score(test_y, preds)
        f1 = f1_score(test_y, preds)
        roc_auc = roc_auc_score(test_y, proba)

        mlflow.log_param("n_estimators", n_estimators)
        mlflow.log_param("max_depth", max_depth)
        mlflow.log_metric("accuracy", accuracy)
        mlflow.log_metric("f1_score", f1)
        mlflow.log_metric("roc_auc", roc_auc)

        print(f"Accuracy: {accuracy:.4f} | F1: {f1:.4f} | ROC-AUC: {roc_auc:.4f}")

        mlflow.sklearn.log_model(
            sk_model=model,
            artifact_path="model",
            registered_model_name="DEM"
        )
        print("DONE!!")
