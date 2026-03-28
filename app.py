import os
import mlflow
import mlflow.sklearn
import mlflow.tracking
import pandas as pd
from flask import Flask, request, jsonify

app = Flask(__name__)

URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:8082")
MODEL_NAME = "DEM"
mlflow.set_tracking_uri(URI)

# Pima Diabetes feature columns (no target/Outcome)
FEATURE_COLS = [
    "Pregnancies", "Glucose", "BloodPressure", "SkinThickness",
    "Insulin", "BMI", "DiabetesPedigreeFunction", "Age"
]

model = None


def load_model():
    try:
        client = mlflow.tracking.MlflowClient()
        versions = client.search_model_versions(
            f"name='{MODEL_NAME}'",
            order_by=["version_number DESC"],
            max_results=1
        )
        if not versions:
            print("Model not found")
            return None
        latest_version = versions[0].version
        model_uri = f"models:/{MODEL_NAME}/{latest_version}"
        model = mlflow.sklearn.load_model(model_uri)
        return model
    except Exception as e:
        print(f"Error loading model: {e}")
        return None


@app.route("/health", methods=["GET"])
def health():
    if model is not None:
        return jsonify({"status": "ok", "model_loaded": True})
    else:
        return jsonify({"status": "error", "model_loaded": False}), 500


@app.route("/predict", methods=["POST"])
def predict():
    if model is None:
        return jsonify({"error": "Model not loaded. Please ensure MLflow is running and the model is registered"}), 500

    try:
        data = request.get_json()
        df = pd.DataFrame(data, columns=FEATURE_COLS)
        prediction = model.predict(df)
        probability = model.predict_proba(df)[:, 1].tolist()
        return jsonify({
            "prediction": prediction.tolist(),   # 0 or 1
            "probability_diabetic": probability  # confidence score
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


if __name__ == "__main__":
    print("Starting the server", flush=True)
    model = load_model()
    app.run(host="0.0.0.0", port=5001)
