#!/bin/bash

# Create airflow namespace
kubectl create namespace airflow --dry-run=client -o yaml | kubectl apply -f -

# Apply RBAC: Role + RoleBinding so Airflow can launch/manage pods
kubectl apply -f - <<EOF
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  namespace: airflow
  name: pod-launcher
rules:
  - apiGroups: [""]
    resources: ["pods", "pods/log"]
    verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  - apiGroups: [""]
    resources: ["pods/exec"]
    verbs: ["get", "create"]
  - apiGroups: [""]
    resources: ["events"]
    verbs: ["get", "list", "watch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  namespace: airflow
  name: pod-launcher-binding
subjects:
  - kind: ServiceAccount
    name: airflow-worker  # Default SA for worker (or webserver in LocalExecutor)
    namespace: airflow
  - kind: ServiceAccount
    name: airflow-scheduler
    namespace: airflow
  - kind: ServiceAccount
    name: airflow-webserver
    namespace: airflow
roleRef:
  kind: Role
  name: pod-launcher
  apiGroup: rbac.authorization.k8s.io
EOF

# Create configmap for DAGs from local file
kubectl create configmap airflow-dags --from-file=diabetes_dag.py -n airflow --dry-run=client -o yaml | kubectl apply -f -

# Add Apache Airflow helm repo
helm repo add apache-airflow https://airflow.apache.org
helm repo update

# Install Airflow via Helm
helm upgrade --install airflow apache-airflow/airflow \
  --namespace airflow \
  -f airflow-values.yaml \
  --version 1.16.0 \
  --timeout 15m

echo "Airflow is ready. Port-forward with:"
echo "kubectl port-forward svc/airflow-webserver 8080:8080 -n airflow"
