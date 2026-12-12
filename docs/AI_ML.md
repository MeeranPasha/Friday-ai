# FRIDAY AI — Traffic and AI/ML Workflow

## Supported collection sources

- `CSV_DATASET`: Locally uploaded CIC-IDS2017-style or UNSW-NB15-style flow data.
- `APPLICATION_LOG`: Authorized application log observations.

The observation API currently accepts only `CSV_DATASET` and
`APPLICATION_LOG`. `SIMULATED` and `LIVE_CAPTURE` are not accepted: FRIDAY does
not yet generate packet flows or capture live packets.

No packet payload or credential content is collected.

## Persisted observation fields

Traffic observations store source/destination addresses and ports, protocol,
duration, forward/backward packet counts, sent/received packet counts, byte
count, packet-size statistics, packet/byte rates, inter-arrival mean,
TCP flag count, collection source/status, and UTC observation time.

Packet loss is calculated only when both sent and received packet counts are
available:

`(sent - received) / sent * 100`

## Preprocessing

The reusable schema is defined in `src/app/ml/preprocessing.py`.
Numeric columns support common aliases for CIC-IDS2017 and UNSW-NB15 CSVs.
Missing values remain missing until scikit-learn median imputation.
Malformed numeric values and negative values are rejected.
Protocol names are mapped to numeric protocol codes.
Training and prediction use the same feature-name order and pipeline.

## Dataset setup

1. Obtain an authorized copy of CIC-IDS2017 or UNSW-NB15.
2. Verify the dataset licence and academic-use restrictions.
3. Place a CSV under a local path.
4. Upload it through `POST /api/ml/train` as the `dataset` multipart field.

FRIDAY does not download datasets automatically and does not fabricate records.
The upload limit is 100 MB and the loader processes at most 500000 rows.

## Isolation Forest

The model pipeline performs median imputation, standard scaling, and
`sklearn.ensemble.IsolationForest` training. Training parameters include:

- contamination
- random seed
- 200 estimators

The trusted joblib artifact is written below the Flask instance directory.
The API refuses to load an artifact whose basename is outside that directory.

Anomaly scores are not calibrated probabilities. The decision-function score is
higher for more normal observations. The model's `predict=-1` result is mapped
to `ANOMALOUS`; `predict=1` is mapped to `NORMAL`.

## Labelled evaluation

Label columns named `Label`, `Class`, `Attack`, or `Attack Label` are mapped.
Benign/normal values map to normal (1). Attack/anomaly values map to attack (0).
The evaluation uses a reproducible stratified 25 percent test split and persists
accuracy, precision, recall, F1, false-positive rate, detection rate and the
confusion matrix.

## CIC-IDS2017 local integration

The application discovers `MachineLearningCSV/MachineLearningCVE` recursively.
All eight standard CIC-IDS2017 CSV files are inventoried and can be sampled for
training without modifying or copying the source files.

Verified 300,000-record methodology:

- Combined sampling: deterministic seed 42
- Maximum processed sample: 300,000 records
- Normal records: 165,777
- Attack records: 134,223
- Invalid rows rejected: 108
- Training: normal records from a stratified 75 percent training split only
- Test: held-out stratified 25 percent split
- Isolation Forest contamination: 0.05
- Estimators: 200
- Attack = predicted/anomaly label 0
- Normal = predicted/normal label 1

Measured held-out results:

- Accuracy: 0.576293
- Precision: 0.646894
- Recall/detection rate: 0.116671
- F1: 0.197687
- False-positive rate: 0.051564
- Confusion matrix: `[[3915, 29641], [2137, 39307]]`

These are the first real persisted CIC-IDS2017 results produced by this
implementation. They are not calibrated probabilities and should not be
presented as production-grade detection performance.
