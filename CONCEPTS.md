# MLOps Platform — Concepts, Architecture & Execution Flow

A complete reference for engineers working on or learning from this project.

---

## What is MLOps?

MLOps (Machine Learning Operations) is the practice of applying DevOps principles to machine learning systems. It bridges the gap between data science (model development) and software engineering (production deployment).

Without MLOps:
- Models are trained locally and never make it to production
- There is no tracking of what parameters produced what results
- Retraining is manual and error-prone
- There is no monitoring of model or system health

With MLOps:
- Every training run is logged and reproducible
- Models are versioned and promoted through stages
- Retraining is automated via pipelines
- The system is observable end-to-end

---

## Platform Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Ubuntu Host Machine                       │
│                                                             │
│  uv run train_mlflow.py        uv run export_data.py        │
│           │                           │                     │
│           ▼                           ▼                     │
│  ┌─────────────────────────────────────────────────────┐   │
│  │              Kind Kubernetes Cluster                 │   │
│  │                                                     │   │
│  │  ┌──────────┐   ┌──────────┐   ┌────────────────┐  │   │
│  │  │  MLflow  │   │ Airflow  │   │  Model Server  │  │   │
│  │  │ :8082    │   │ :8083    │   │  Flask :5002   │  │   │
│  │  │          │   │          │   │                │  │   │
│  │  │ Tracking │   │  DAG     │──▶│  /health       │  │   │
│  │  │ Registry │◀──│  K8s Pod │   │  /predict      │  │   │
│  │  │ Artifacts│   │  Train   │   │                │  │   │
│  │  └────┬─────┘   └──────────┘   └───────┬────────┘  │   │
│  │       │                                │            │   │
│  │  ┌────▼─────┐                   reads model        │   │
│  │  │ Postgres │                   from MLflow        │   │
│  │  │ (mlflow) │                          │            │   │
│  │  └──────────┘                          ▼            │   │
│  │                                 MLflow Registry     │   │
│  │  ┌─────────────────────────────────────────────┐   │   │
│  │  │         Prometheus + Grafana :3000           │   │   │
│  │  │         (monitors entire cluster)            │   │   │
│  │  └─────────────────────────────────────────────┘   │   │
│  └─────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

---

## Component Deep Dive

### 1. Kind (Kubernetes in Docker)

**What it is:** Kind runs a full Kubernetes cluster inside Docker containers. Each node (control-plane, worker) is a Docker container.

**Why we use it:** Allows running a real Kubernetes cluster locally without a cloud provider or VM setup.

**Our cluster:** 1 control-plane + 2 worker nodes defined in `kind-config.yaml`.

**Key concept — extraPortMappings:**
```yaml
extraPortMappings:
  - containerPort: 30000
    hostPort: 8080    # Docker Desktop permanently binds this
  - containerPort: 30001
    hostPort: 8081    # Docker Desktop permanently binds this
```
This is why we use ports 8082 and 8083 for our services — 8080 and 8081 are taken by Kind itself.

**Key commands:**
```bash
kind create cluster --name mlops-cluster1 --config kind-config.yaml
kind load docker-image <image>:<tag> --name mlops-cluster1   # inject local images into cluster
kind delete cluster --name mlops-cluster1
```

---

### 2. MLflow

**What it is:** An open-source platform for managing the ML lifecycle — experiment tracking, model versioning, and serving.

**Why we use it:** Without MLflow, you lose track of which hyperparameters gave which results. MLflow gives every training run a unique ID and stores all metrics, parameters, and model artifacts.

**Components running in our cluster:**
- `mlflow` pod — the tracking server + artifact proxy
- `mlflow-postgresql` pod — stores experiment metadata (runs, metrics, params)
- Artifact storage — model files stored in `/tmp/mlartifacts` inside the mlflow pod

**Key concept — artifact storage:**
MLflow stores model binaries separately from metadata. Our setup uses "proxied artifact storage" — the MLflow server itself serves the artifacts via HTTP. This means:
- If the MLflow pod restarts, `/tmp` is wiped and artifacts are lost
- Fix: re-run training to regenerate artifacts, then restart the model server

**Key concept — Model Registry:**
After training, the model is registered under a name (`DEM`) with an auto-incrementing version number. The Flask model server always loads the latest version.

```
Experiment Run → log_model() → Model Registry → DEM v1, v2, v3...
```

**Tracking URI inside vs outside cluster:**
- Outside cluster (local training): `http://localhost:8082`
- Inside cluster (Airflow DAG, model server): `http://mlflow.mlflow.svc.cluster.local`

---

### 3. Flask Model Server (`app.py`)

**What it is:** A lightweight REST API that loads the trained model from MLflow and serves predictions over HTTP.

**Endpoints:**
| Endpoint | Method | Purpose |
|---|---|---|
| `/health` | GET | Returns `{"status":"ok","model_loaded":true/false}` |
| `/predict` | POST | Accepts JSON feature array, returns prediction + probability |

**How it loads the model:**
```python
client.search_model_versions("name='DEM'", order_by=["version_number DESC"])
# Gets latest version number, then loads:
mlflow.sklearn.load_model(f"models:/DEM/{latest_version}")
```

**Key concept — model loading at startup:**
The model is loaded once when the container starts. If MLflow is unavailable at startup, `model_loaded` will be `False` and `/predict` will return an error. This is why the MLflow port-forward must be running before the model server pod starts.

**Deployed as:** Kubernetes Deployment + ClusterIP Service → accessed via `kubectl port-forward` on port 5002.

---

### 4. Docker & Dockerfiles

**Two images in this project:**

**`Dockerfile` → `diabetes-model-server:latest`**
- Base: `python:3.9-slim`
- Contains: `app.py` + all Python dependencies
- Purpose: serves the Flask REST API in Kubernetes
- Runs: `python app.py`

**`Dockerfile.mlops` → `diabetes-mlops:latest`**
- Base: `python:3.9-slim`
- Contains: `train_mlflow.py` + `data/diabetes.csv` + all dependencies
- Purpose: used by Airflow to run training inside a K8s Pod
- Runs: `./run_pipeline.sh` → `python train_mlflow.py`

**Key concept — `kind load docker-image`:**
By default, Kubernetes pulls images from Docker Hub. Since our images are local, we must manually inject them into the Kind cluster's image cache. `imagePullPolicy: Never` in the manifests tells Kubernetes to never pull from a registry and only use the local cache.

---

### 5. Kubernetes Manifests (`k8s-manifest.yaml`)

**What it deploys:**

```
Deployment: diabetes-model-server
  └── Pod
        └── Container: model-server
              image: diabetes-model-server:latest
              imagePullPolicy: Never
              port: 5001
              env: MLFLOW_TRACKING_URI=http://mlflow.mlflow.svc.cluster.local

Service: diabetes-model-service (ClusterIP)
  └── port 80 → targetPort 5001
```

**Key concept — ClusterIP vs NodePort vs LoadBalancer:**
- ClusterIP: only accessible inside the cluster (we use port-forward to reach it from outside)
- NodePort: exposes on a static port on every node
- LoadBalancer: cloud provider gives you an external IP

We use ClusterIP everywhere and `kubectl port-forward` for local access.

**Key concept — Kubernetes DNS:**
Inside the cluster, services are reachable via:
`<service-name>.<namespace>.svc.cluster.local`

So MLflow at namespace `mlflow` is: `http://mlflow.mlflow.svc.cluster.local`

---

### 6. Apache Airflow

**What it is:** A workflow orchestration platform. You define pipelines as DAGs (Directed Acyclic Graphs) in Python. Airflow schedules and monitors those pipelines.

**Why we use it:** Automates retraining. Instead of manually running `train_mlflow.py`, Airflow triggers a Kubernetes Pod to do it on demand or on a schedule.

**Our DAG (`diabetes_dag.py`):**
```
diabetes_training_k8s
    └── train_model_in_k8s (KubernetesPodOperator)
            └── Spawns a Pod using diabetes-mlops:latest
                    └── Runs train_mlflow.py
                            └── Registers new model version in MLflow
```

**Key concept — KubernetesPodOperator:**
This Airflow operator creates a new Kubernetes Pod for each task run. The pod runs the training job, streams logs back to Airflow, then deletes itself when done (`is_delete_operator_pod=True`).

**Key concept — RBAC (Role-Based Access Control):**
Airflow needs permission to create/delete pods in the `airflow` namespace. We create a `Role` (pod-launcher) and bind it to Airflow's service accounts. Without this, the KubernetesPodOperator would fail with a permissions error.

**Key concept — DAG distribution via ConfigMap:**
Instead of a git repo, we inject the DAG file into a Kubernetes ConfigMap and mount it into both the scheduler and webserver pods at `/opt/airflow/dags/diabetes_dag.py`.

ConfigMap mounting uses `subPath` to avoid a Kubernetes bug where the symlinks created by volume mounts confuse Airflow's DAG scanner with a recursive loop error.

**Components:**
- `airflow-scheduler` — scans for DAGs, schedules and triggers tasks
- `airflow-webserver` — UI at http://localhost:8083
- `airflow-triggerer` — handles deferrable operators
- `airflow-postgres` — stores DAG run history, task states, metadata
- `airflow-statsd` — metrics collection

**Why we deploy our own PostgreSQL:**
The Airflow Helm chart bundles Bitnami's PostgreSQL, but those Docker images are no longer available on Docker Hub. We deploy an official `postgres:13` StatefulSet and point Airflow to it via `data.metadataConnection` in `airflow-values.yaml`.

---

### 7. Prometheus + Grafana

**What they are:**
- Prometheus: time-series metrics database. Scrapes metrics from Kubernetes nodes, pods, and services.
- Grafana: visualization layer on top of Prometheus. Provides dashboards for CPU, memory, network, pod health.

**Why we use them:** Without monitoring, you have no visibility into whether your training jobs are causing resource spikes, whether pods are healthy, or whether the cluster is under stress.

**What we monitor:**
- Kubernetes node CPU/memory usage
- Pod resource consumption during Airflow DAG runs
- Cluster-level health (ready nodes, running pods)

**Installed via:** `kube-prometheus-stack` Helm chart — bundles Prometheus Operator, Prometheus, Grafana, Alertmanager, and pre-built Kubernetes dashboards.

---

## Data Flow

### Training Flow (Local)

```
data/diabetes.xlsx
       │
       ▼
export_data.py
       │  reads xlsx/csv, writes data/diabetes.csv
       ▼
train_mlflow.py
       │  reads data/diabetes.csv
       │  trains RandomForestClassifier
       │  logs params + metrics to MLflow
       │  registers model as DEM vN
       ▼
MLflow (http://localhost:8082)
       │  stores run metadata in PostgreSQL
       │  stores model artifacts in /tmp/mlartifacts
       ▼
Model Registry: DEM → version N (READY)
```

### Inference Flow

```
HTTP POST /predict
[{"Pregnancies":6,"Glucose":148,...}]
       │
       ▼
Flask app (app.py) running in K8s pod
       │  loads DEM latest version from MLflow at startup
       │  runs model.predict(df)
       ▼
{"prediction":[1],"probability_diabetic":[0.9]}
```

### Automated Retraining Flow (Airflow)

```
Airflow UI → Trigger DAG
       │
       ▼
airflow-scheduler
       │  creates KubernetesPodOperator task
       ▼
New Pod: diabetes-mlops:latest
       │  runs train_mlflow.py
       │  MLFLOW_TRACKING_URI=http://mlflow.mlflow.svc.cluster.local
       ▼
MLflow Model Registry
       │  registers DEM vN+1
       ▼
Airflow marks task SUCCESS
       │
       ▼
(Optional) Restart model server to pick up new version:
kubectl rollout restart deployment/diabetes-model-server
```

---

## The ML Model

**Dataset:** Pima Indians Diabetes Dataset — 768 patients, 8 features, binary outcome (diabetic/not diabetic).

**Features:**
| Feature | Description |
|---|---|
| Pregnancies | Number of pregnancies |
| Glucose | Plasma glucose concentration |
| BloodPressure | Diastolic blood pressure (mm Hg) |
| SkinThickness | Triceps skin fold thickness (mm) |
| Insulin | 2-hour serum insulin (mu U/ml) |
| BMI | Body mass index |
| DiabetesPedigreeFunction | Diabetes heredity score |
| Age | Age in years |

**Model:** RandomForestClassifier (scikit-learn)

**Hyperparameters (configurable via env vars):**
```bash
N_ESTIMATORS=100   # number of trees
MAX_DEPTH=None     # tree depth (None = unlimited)
```

**Metrics logged to MLflow:**
- `accuracy` — fraction of correct predictions (~0.72)
- `f1_score` — harmonic mean of precision and recall (~0.61)
- `roc_auc` — area under the ROC curve (~0.81)

---

## Helm Charts Used

| Chart | Repo | Version | Purpose |
|---|---|---|---|
| `community-charts/mlflow` | community-charts | latest | MLflow tracking server |
| `apache-airflow/airflow` | apache-airflow | 1.16.0 | Workflow orchestration |
| `prometheus-community/kube-prometheus-stack` | prometheus-community | latest | Monitoring stack |

**What Helm does:** Helm is the package manager for Kubernetes. A Helm chart is a collection of Kubernetes YAML templates with configurable values. `helm upgrade --install` installs or upgrades a release idempotently.

---

## Key Kubernetes Concepts Used

| Concept | What it does in this project |
|---|---|
| Deployment | Manages the Flask model server pod — ensures 1 replica always runs |
| StatefulSet | Manages PostgreSQL pods — gives stable network identity and persistent storage |
| Service (ClusterIP) | Internal load balancer — routes traffic to pods by label selector |
| ConfigMap | Stores the Airflow DAG file and mounts it into scheduler/webserver pods |
| Secret | Stores database passwords (managed by Helm) |
| Role + RoleBinding | Grants Airflow permission to create/delete pods in its namespace |
| PersistentVolumeClaim | Gives PostgreSQL persistent disk storage that survives pod restarts |
| Namespace | Isolates components: `mlflow`, `airflow`, `monitoring`, `default` |

---

## Things an Engineer Should Know

### Why artifacts are lost when the MLflow pod restarts
MLflow stores model files in `/tmp/mlartifacts` inside the pod. `/tmp` is ephemeral — it dies with the pod. Production setups use S3, GCS, or a PVC for artifact storage. In this local setup, re-running training restores the artifacts.

### Why `imagePullPolicy: Never` is required
Kind loads images into its own internal containerd registry. If `imagePullPolicy` is not `Never`, Kubernetes will try to pull from Docker Hub and fail because `diabetes-model-server:latest` doesn't exist there.

### Why port-forwards die
`kubectl port-forward` is not a production solution — it's a tunnel that exists only as long as the process runs. If the terminal closes, the pod restarts, or the API server blips, the tunnel drops. Use a real Ingress controller for persistent access.

### Why the model server shows `model_loaded: false` sometimes
The Flask app loads the model once at container startup. If MLflow is unreachable at that moment (pod restarting, port-forward not running), the model load fails silently. Restart the model server pod after MLflow is confirmed healthy.

### Why we use LocalExecutor in Airflow
Airflow supports multiple executors:
- `LocalExecutor` — runs tasks as subprocesses on the scheduler (simple, no extra workers)
- `CeleryExecutor` — distributes tasks to separate worker pods via a message queue (requires Redis)
- `KubernetesExecutor` — each task runs in its own pod

We use `LocalExecutor` for simplicity. The `KubernetesPodOperator` still launches a separate K8s pod for the actual training — this is different from the executor type.

### The difference between KubernetesPodOperator and KubernetesExecutor
- `KubernetesExecutor` — determines HOW Airflow runs tasks (each task = a pod)
- `KubernetesPodOperator` — is a task type that explicitly launches a pod with a specific image

We use `LocalExecutor` + `KubernetesPodOperator`. The scheduler runs tasks locally, but the training task itself spawns a pod.

### Why subPath is needed for the DAG ConfigMap mount
When Kubernetes mounts a ConfigMap as a directory volume, it creates symlinks inside the directory (e.g., `..data → ..2026_03_27_...`). Airflow's DAG scanner detects these symlinks as a recursive directory loop and throws a `RuntimeError`. Mounting with `subPath: diabetes_dag.py` mounts only the file directly, bypassing the symlink structure entirely.
