# Moving This App to AWS Kubernetes (EKS) + Auto Scaling

---

## What Changes vs Local Setup

| Local (Kind) | AWS (EKS) |
|---|---|
| Kind cluster in Docker | EKS cluster on EC2 nodes |
| `kubectl port-forward` | ALB Ingress (real public URLs) |
| `imagePullPolicy: Never` | Images pushed to ECR (AWS registry) |
| Manual postgres StatefulSet | RDS PostgreSQL (managed) |
| `/tmp` for MLflow artifacts | S3 bucket for artifacts |
| Fixed 3 nodes | Auto Scaling Groups |
| No SSL | ACM certificates + HTTPS |

---

## AWS Services You Would Use

```
Route 53          → DNS (your domain)
ACM               → SSL certificates
ALB               → Load balancer (replaces port-forward)
EKS               → Kubernetes cluster
EC2               → Worker nodes
ECR               → Docker image registry (replaces kind load)
S3                → MLflow artifact storage (replaces /tmp)
RDS               → PostgreSQL (replaces our manual postgres pods)
CloudWatch        → Logging + monitoring (replaces Grafana optionally)
IAM               → Permissions
```

---

## Architecture on AWS

```
Internet
    │
    ▼
Route 53 (your-domain.com)
    │
    ▼
ALB (Application Load Balancer)
    │
    ├──▶ /mlflow      → MLflow Service     (EKS pod)
    ├──▶ /airflow     → Airflow Service    (EKS pod)
    ├──▶ /predict     → Model Server       (EKS pods × N)
    └──▶ /grafana     → Grafana Service    (EKS pod)
              │
              ▼
        EKS Cluster
        ├── Node Group 1 (t3.medium × 2)  ← always on
        │       └── MLflow, Airflow, Grafana
        └── Node Group 2 (t3.large × 0-10) ← auto scales
                └── Model Server pods

              │
              ▼
        AWS Managed Services
        ├── RDS PostgreSQL  ← Airflow + MLflow metadata
        └── S3 Bucket       ← MLflow artifacts (model files)
```

---

## Step by Step Migration

### Step 1 — Push Images to ECR

```bash
# Authenticate
aws ecr get-login-password --region us-east-1 | \
  docker login --username AWS --password-stdin <account>.dkr.ecr.us-east-1.amazonaws.com

# Create repos
aws ecr create-repository --repository-name diabetes-model-server
aws ecr create-repository --repository-name diabetes-mlops

# Tag and push
docker tag diabetes-model-server:latest <account>.dkr.ecr.us-east-1.amazonaws.com/diabetes-model-server:latest
docker push <account>.dkr.ecr.us-east-1.amazonaws.com/diabetes-model-server:latest
```

### Step 2 — Create EKS Cluster

```bash
eksctl create cluster \
  --name mlops-cluster \
  --region us-east-1 \
  --nodegroup-name standard-workers \
  --node-type t3.medium \
  --nodes 2 \
  --nodes-min 2 \
  --nodes-max 10 \
  --managed
```

### Step 3 — Point MLflow to S3 + RDS

```bash
# In mlflow helm values:
artifactRoot: s3://your-bucket/mlartifacts
backendStore: postgresql://user:pass@rds-endpoint:5432/mlflow
```

### Step 4 — Install ALB Ingress Controller

```bash
helm install aws-load-balancer-controller \
  eks/aws-load-balancer-controller \
  -n kube-system \
  --set clusterName=mlops-cluster
```

### Step 5 — Add Ingress to k8s-manifest.yaml

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: mlops-ingress
  annotations:
    kubernetes.io/ingress.class: alb
    alb.ingress.kubernetes.io/scheme: internet-facing
spec:
  rules:
    - host: api.your-domain.com
      http:
        paths:
          - path: /predict
            pathType: Prefix
            backend:
              service:
                name: diabetes-model-service
                port:
                  number: 80
```

---

## Auto Scaling — 2 Levels

### Level 1 — Pod Scaling (HPA)

Scales the number of **pods** based on CPU/memory/requests.

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: model-server-hpa
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: diabetes-model-server
  minReplicas: 2
  maxReplicas: 20
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 60
```

```
Low traffic  → 2 pods
High traffic → up to 20 pods (auto)
```

### Level 2 — Node Scaling (Cluster Autoscaler)

Scales the number of **EC2 nodes** when pods can't be scheduled.

```bash
helm install cluster-autoscaler autoscaler/cluster-autoscaler \
  --set autoDiscovery.clusterName=mlops-cluster \
  --set awsRegion=us-east-1
```

```
Pods pending (no space) → Cluster Autoscaler adds EC2 nodes
Traffic drops           → Cluster Autoscaler removes EC2 nodes
```

---

## Scaling Flow With Traffic

```
1 user/min          → 2 model-server pods, 2 EC2 nodes
100 users/min       → HPA scales to 5 pods
500 users/min       → HPA scales to 12 pods, nodes full
                    → Cluster Autoscaler adds 2 more EC2 nodes
Traffic drops       → HPA scales pods down
                    → Cluster Autoscaler removes idle EC2 nodes
```

---

## Cost Estimate (rough)

| Service | Cost/month |
|---|---|
| EKS control plane | $73 |
| EC2 t3.medium × 2 (always on) | ~$60 |
| EC2 t3.large × N (auto scaled) | pay per use |
| RDS db.t3.micro | ~$25 |
| S3 (artifacts) | ~$1-5 |
| ALB | ~$20 |
| **Base total** | **~$180/month** |

---

## What You Don't Need to Change

- `train_mlflow.py` — works as-is (just point to new MLflow URL)
- `app.py` — works as-is
- `diabetes_dag.py` — works as-is (just update image URI to ECR)
- Airflow setup — same Helm chart, just RDS backend instead of local postgres

The core application code is **already cloud-ready**. Only the infrastructure layer changes.
