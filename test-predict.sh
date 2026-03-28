#!/bin/bash
# Test the /predict endpoint on the running model server
# Columns: Pregnancies, Glucose, BloodPressure, SkinThickness,
#          Insulin, BMI, DiabetesPedigreeFunction, Age

curl -X POST http://localhost:5002/predict \
  -H "Content-Type: application/json" \
  -d '[{"Pregnancies":6,"Glucose":148,"BloodPressure":72,"SkinThickness":35,"Insulin":0,"BMI":33.6,"DiabetesPedigreeFunction":0.627,"Age":50}]'
