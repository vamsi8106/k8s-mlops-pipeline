#!/bin/bash

# Add community helm charts repo
helm repo add community-charts https://community-charts.github.io/helm-charts
helm repo update

# Install MLflow with PostgreSQL backend and artifact storage
helm upgrade --install mlflow community-charts/mlflow \
  --namespace mlflow --create-namespace \
  --set backendStore.databaseMigration=true \
  --set postgresql.enabled=true \
  --set postgresql.auth.password=password \
  --set postgresql.auth.username=mlflow \
  --set postgresql.auth.database=mlflow \
  --set artifactRoot.proxiedArtifactStorage=true \
  --set artifactRoot.defaultArtifactRoot="mlflow-artifacts:/mlartifacts" \
  --set extraEnvVars.MLFLOW_SERVER_ALLOWED_HOSTS="*" \
  --set extraArgs.artifacts-destination="/tmp/mlartifacts" \
  --set extraFlags[0]=serveArtifacts

# Wait for MLflow pod to be ready
kubectl wait --for=condition=ready pod -l app.kubernetes.io/name=mlflow -n mlflow --timeout=300s

# Port-forward MLflow service to localhost:8081
kubectl port-forward svc/mlflow -n mlflow 8082:80 &

echo "MLFLOW is ready at :: http://localhost:8082"
