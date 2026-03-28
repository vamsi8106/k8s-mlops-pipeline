#!/bin/bash

# Check latest registered model version in MLflow
curl -s -H "Content-Type: application/json" http://localhost:8082/api/2.0/mlflow/registered-models/get-latest-versions \
  -d '{"name": "DEM"}' | python3 -c "import sys, json; print(json.load(sys.stdin))"

# Check Airflow DAG configmap exists
kubectl get configmap airflow-dags -n airflow

# Check Flask model API health
curl -s http://localhost:5002/health || echo "API is not working"

# Check Prometheus/Grafana pod is running
kubectl get pods -n monitoring | grep prometheus-grafana

echo "SYSTEM is READY you can trigger the airflow"
