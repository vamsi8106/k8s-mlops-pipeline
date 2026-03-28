# Local MLOps Platform — Setup & Run Guide (Ubuntu)

A production-grade MLOps platform running locally on Kubernetes using:
**Kind → MLflow → Flask Model Server → Airflow → Prometheus/Grafana**

> Tested on Ubuntu with Docker Desktop. All issues encountered during setup are documented in the Common Issues section at the bottom.

---

## Port Reference

> Docker Desktop binds ports **8080** and **8081** via kind-config.yaml extraPortMappings. Use the ports below — do NOT use 8080 or 8081.

| Service     | Port-Forward Command                                                      | URL                    | Login       |
|-------------|---------------------------------------------------------------------------|------------------------|-------------|
| MLflow UI   | `kubectl port-forward svc/mlflow -n mlflow 8082:80 &`                    | http://localhost:8082  | —           |
| Airflow UI  | `kubectl port-forward svc/airflow-webserver 8083:8080 -n airflow &`      | http://localhost:8083  | admin/admin |
| Model API   | `kubectl port-forward svc/diabetes-model-service 5002:80 &`              | http://localhost:5002  | —           |
| Grafana UI  | `kubectl port-forward svc/prometheus-grafana -n monitoring 3000:80 &`    | http://localhost:3000  | admin/admin |

---

## Project Structure

```
mlops-yt/
├── data/
│   └── diabetes.xlsx          ← place your data file here before starting
├── kind-config.yaml            # Kubernetes cluster definition
├── mlflow-setup.sh             # Installs MLflow via Helm
├── airflow-setup.sh            # Installs Airflow + RBAC via Helm
├── airflow-values.yaml         # Airflow Helm config (external postgres + probe tuning)
├── monitoring-setup.sh         # Installs Prometheus + Grafana via Helm
├── observ.sh                   # End-to-end health check script
├── export_data.py              # Converts diabetes.xlsx → data/diabetes.csv
├── train_mlflow.py             # Trains RandomForest, logs to MLflow
├── diabetes_dag.py             # Airflow DAG (triggers training in a K8s Pod)
├── app.py                      # Flask API: /health and /predict endpoints
├── Dockerfile                  # Image for the Flask model server
├── Dockerfile.mlops            # Image for Airflow-triggered training jobs
├── k8s-manifest.yaml           # Kubernetes Deployment + Service for model server
├── run_pipeline.sh             # Entrypoint script used inside Dockerfile.mlops
├── requirements.txt            # Python dependencies
└── test-predict.sh             # Quick curl test for the /predict endpoint
```

---

## Prerequisites — Install These First

### 1. Install Docker Engine

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg lsb-release

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
  sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
  https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin

# Allow running docker without sudo (log out and back in after this)
sudo usermod -aG docker $USER
newgrp docker

# Verify
docker --version
```

### 2. Install Kind

```bash
curl -Lo ./kind https://kind.sigs.k8s.io/dl/v0.22.0/kind-linux-amd64
chmod +x ./kind
sudo mv ./kind /usr/local/bin/kind

# Verify
kind --version
```

### 3. Install kubectl

```bash
curl -LO "https://dl.k8s.io/release/$(curl -sL https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
chmod +x kubectl
sudo mv kubectl /usr/local/bin/kubectl

# Verify
kubectl version --client
```

### 4. Install Helm

```bash
curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash

# Verify
helm version
```

### 5. Install uv (Python package manager)

```bash
curl -Ls https://astral.sh/uv/install.sh | sh

# Reload shell so uv is on PATH
source $HOME/.local/bin/env

# Verify
uv --version
```

---

## Before You Begin

```bash
# Place your data file in the data folder
cp /path/to/your/diabetes.xlsx data/diabetes.xlsx

# Verify
ls data/
# Expected: diabetes.xlsx
```

> Note: The file can be a real .xlsx OR a CSV saved with an .xlsx extension — export_data.py handles both automatically.

---

## MODULE 0 — Create the Kubernetes Cluster

```bash
kind create cluster --name mlops-cluster1 --config kind-config.yaml
```

**Check:**
```bash
kubectl cluster-info --context kind-mlops-cluster1
kubectl get nodes
# Expected: 3 nodes (1 control-plane, 2 workers) all STATUS = Ready
```

---

## MODULE 1 — Install MLflow

```bash
chmod +x ./mlflow-setup.sh
./mlflow-setup.sh
```

This script:
- Adds the community-charts Helm repo
- Installs MLflow with PostgreSQL + artifact storage
- Waits for the pod to be ready
- Port-forwards MLflow to **http://localhost:8082**

**Check:**
```bash
kubectl get pods -n mlflow
# Expected: mlflow-* and mlflow-postgresql-* pods Running

# Open in browser:
# http://localhost:8082 → MLflow UI should load
```

> If the port-forward dies, restart it:
> ```bash
> kubectl port-forward svc/mlflow -n mlflow 8082:80 &
> ```

---

## MODULE 1b — Export Data & Train Model Locally

```bash
# Initialize Python environment
uv init
uv add mlflow scikit-learn pandas openpyxl flask psycopg2-binary numpy

# Export xlsx → csv
uv run export_data.py
```

**Check:**
```bash
ls data/
# Expected: diabetes.xlsx  diabetes.csv

head -3 data/diabetes.csv
# Expected: Pregnancies,Glucose,BloodPressure,SkinThickness,Insulin,BMI,DiabetesPedigreeFunction,Age,Outcome
```

```bash
# Train the model (MLflow must be port-forwarded)
uv run train_mlflow.py
```

**Check in browser:**
```
http://localhost:8082

curl -X POST http://localhost:5002/predict -H "Content-Type: application/json" -d '[{"Pregnancies":6,"Glucose":148,"BloodPressure":72,"SkinThickness":35,"Insulin":0,"BMI":33.6,"DiabetesPedigreeFunction":0.627,"Age":50}]'

→ Experiments → Diabetes_RandomForest_v1
→ Should show a run with: accuracy, f1_score, roc_auc
→ Models → DEM → Version 1 should appear
```

---

## MODULE 2 — Build & Deploy the Model Server

```bash
# Build the Flask model server Docker image
docker build -t diabetes-model-server:latest .

# Load it into the Kind cluster
kind load docker-image diabetes-model-server:latest --name mlops-cluster1

# Deploy to Kubernetes
kubectl apply -f k8s-manifest.yaml

# Wait for rollout
kubectl rollout status deployment/diabetes-model-server --timeout=120s
```

**Check:**
```bash
kubectl get pods
# Expected: diabetes-model-server-* Running
```

```bash
# Port-forward the model server
kubectl port-forward svc/diabetes-model-service 5002:80 &

# Test health (open in browser or curl)
curl http://localhost:5002/health
# Expected: {"model_loaded": true, "status": "ok"}

# Test prediction
chmod +x ./test-predict.sh
./test-predict.sh
# Expected: {"prediction": [1], "probability_diabetic": [0.9]}
```

> Note: http://localhost:5002/ returns 404 — that is expected, there is no root route.
> Use /health to check status and /predict (POST only) for predictions.

---

## MODULE 3 — Install Airflow (Orchestration)

```bash
# Build the training image
docker build -t diabetes-mlops:latest -f Dockerfile.mlops .

# Load it into Kind
kind load docker-image diabetes-mlops:latest --name mlops-cluster1

# Deploy Airflow
chmod +x ./airflow-setup.sh
./airflow-setup.sh
# This takes 5-10 minutes
```

**Check:**
```bash
kubectl get pods -n airflow
# Expected: all pods Running
# airflow-postgres-0        1/1 Running
# airflow-scheduler-0       2/2 Running
# airflow-webserver-*       1/1 Running
# airflow-triggerer-0       2/2 Running

kubectl get configmap airflow-dags -n airflow
# Expected: airflow-dags configmap exists
```

```bash
# Port-forward Airflow UI — use port 8083 (8080 is taken by Docker Desktop)
kubectl port-forward svc/airflow-webserver 8083:8080 -n airflow &
```

**Check in browser:**
```
http://localhost:8083
Login: admin / admin
→ DAGs → diabetes_training_k8s should be listed
→ Toggle it ON
→ Click ▶ (Trigger DAG)
→ Click the run → train_model_in_k8s → Logs
→ Should show training output ending with "DONE!!"
```

**After DAG runs, check MLflow:**
```
http://localhost:8082 → Models → DEM → new version should appear
```

---

## MODULE 4 — Install Monitoring (Prometheus + Grafana)

```bash
chmod +x ./monitoring-setup.sh
./monitoring-setup.sh
# Takes 3-5 minutes
```

**Check:**
```bash
kubectl get pods -n monitoring
# Expected: prometheus-grafana-* 3/3 Running
```

**Check in browser:**
```
http://localhost:3000
Login: admin / admin
→ Dashboards → Kubernetes / Compute Resources → Cluster
→ Trigger the Airflow DAG and watch CPU spikes appear live
```

---

## MODULE 5 — End-to-End Health Check

```bash
chmod +x ./observ.sh
./observ.sh
```

**Expected output:**
```
{'model_versions': [{'name': 'DEM', 'version': '3', 'status': 'READY', ...}]}
NAME           DATA   AGE
airflow-dags   1      ...
{"model_loaded":true,"status":"ok"}
prometheus-grafana-...   3/3   Running
SYSTEM is READY you can trigger the airflow
```

---

## Restart Port-Forwards (run after every reboot or if sites stop loading)

```bash
pkill -f "kubectl port-forward" || true
sleep 1
kubectl port-forward svc/mlflow -n mlflow 8082:80 &
kubectl port-forward svc/airflow-webserver 8083:8080 -n airflow &
kubectl port-forward svc/diabetes-model-service 5002:80 &
kubectl port-forward svc/prometheus-grafana -n monitoring 3000:80 &
```

> If MLflow pod restarts and the model server shows `model_loaded: false`, re-run training then restart the model server:
> ```bash
> uv run train_mlflow.py
> kubectl rollout restart deployment/diabetes-model-server
> ```

---

## Teardown

### Stop Everything (keep cluster alive)

```bash
pkill -f "kubectl port-forward" || true
```

Kills all port-forwards. Pods keep running in the cluster — nothing is lost.

---

### Start Everything Again

```bash
# Start all port-forwards
kubectl port-forward svc/mlflow -n mlflow 8082:80 &
kubectl port-forward svc/airflow-webserver 8083:8080 -n airflow &
kubectl port-forward svc/diabetes-model-service 5002:80 &
kubectl port-forward svc/prometheus-grafana -n monitoring 3000:80 &

# Verify all are up
sleep 5
curl -s -o /dev/null -w "MLflow:  %{http_code}\n" http://localhost:8082
curl -s -o /dev/null -w "Airflow: %{http_code}\n" http://localhost:8083
curl -s -o /dev/null -w "Model:   %{http_code}\n" http://localhost:5002/health
curl -s -o /dev/null -w "Grafana: %{http_code}\n" http://localhost:3000
```

> If model shows `model_loaded: false` after restart, re-train:
> ```bash
> uv run train_mlflow.py
> kubectl rollout restart deployment/diabetes-model-server
> ```

---

### Permanently Delete Everything

```bash
# Kill port-forwards
pkill -f "kubectl port-forward" || true

# Delete the entire Kind cluster (removes ALL pods, services, namespaces, data)
kind delete cluster --name mlops-cluster1

# Remove Docker images
docker rmi diabetes-model-server:latest diabetes-mlops:latest

# Remove Python virtual environment
rm -rf .venv
```

After this, nothing remains — the cluster, all pods, all Helm releases, and all data are gone. To start fresh, go back to MODULE 0.

---

## Common Issues & Fixes

| Problem | Fix |
|---|---|
| `permission denied` running docker | `sudo usermod -aG docker $USER` then `newgrp docker` |
| `no nodes found for cluster` | Use `--name mlops-cluster1` not `mlops-cluster` |
| `uv: command not found` | `source $HOME/.local/bin/env` |
| Port 8080 or 8081 already in use | Docker Desktop occupies these — use 8082 (MLflow) and 8083 (Airflow) instead |
| `This site can't be reached` | Port-forward died — re-run the Restart Port-Forwards block above |
| MLflow artifacts lost after pod restart | Re-run `uv run train_mlflow.py` then `kubectl rollout restart deployment/diabetes-model-server` |
| `model_loaded: false` in health check | MLflow pod restarted and lost artifacts — re-train as above |
| Airflow webserver in CrashLoopBackOff | Liveness probe timeout — already fixed in airflow-values.yaml with increased initialDelaySeconds |
| Airflow DAG not visible | ConfigMap symlink bug — already fixed in airflow-values.yaml with subPath mount |
| Airflow PostgreSQL ImagePullBackOff | Bitnami image unavailable — airflow-setup.sh deploys official postgres:13 instead |
| `ImagePullBackOff` on training pod | Re-run `kind load docker-image diabetes-mlops:latest --name mlops-cluster1` |
| MLflow pod not ready | `kubectl describe pod -n mlflow` to see errors |
| Helm repo not found | Re-run `helm repo add` commands from the setup scripts |
| `/predict` returns 405 | Correct — use POST not GET. Run `./test-predict.sh` to test |
