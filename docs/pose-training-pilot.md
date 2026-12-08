# Pose training pilot

## Review clips in the app

Open **Analyze → Check throw-count accuracy locally**. Choose a clip, let the browser run pose estimation, and mark each completed throw with its arm and punch type. After confirming you reviewed the whole clip, choose a verdict and save using a consistent person ID. Reviews and keypoints are saved in that browser. Export them as JSON to keep a copy or run calibration:

```powershell
python -m scripts.calibrate_throw_counter path/to/toptiger-throw-reviews.json --holdout-person boxer-02
```

The command searches extension, return, and timing thresholds using the other boxers. It reports baseline and calibrated precision, recall, and F1 on the held-out boxer. It does not automatically replace production thresholds. Saved punch-type labels are inputs for a future classifier.

## Train a throw detector

With NumPy installed, run the learned detector experiment on an export with at least two boxer IDs:

```powershell
python -m scripts.train_throw_detector path/to/toptiger-throw-reviews.json --output data/throw-detector-v1.json
```

The script learns from MediaPipe Lite keypoint sequences and compares with the original extension rule at ±0.30 seconds, holding out one boxer at a time. It saves the cross-validation results and a final set of weights fitted on all reviews. Local Video Review uses the bundled v1 trained weights by default and shows the extension rule as a comparison. This detector predicts throw timing and arm. Punch-type classification and MediaPipe weight training require separate models.

## Batch video preparation

Create a CSV with `clip_id,video,person_id,session_id,stance`. Use consented clips, stable pseudonymous person and session IDs, and video paths relative to the manifest directory. Stance can be `orthodox`, `southpaw`, or blank for manual review. Keep the manifest and exports in private storage.

From the repository root, with `requirements-pose.txt` installed, run:

```powershell
python -m scripts.prepare_pose_pilot path/to/clips.csv path/to/new-pilot --model models/pose_landmarker_lite.task
```

The command selects up to 500 clips with a repeatable seed. Use `--limit 3` for a smoke test. Each exported JSON contains timestamped MediaPipe landmarks sampled at up to 30 Hz, both raw and normalized by mid-hip and shoulder width. Each landmark has `x`, `y`, `z`, and visibility in that order. Missing poses have empty arrays. Unusable normalization anchors produce null normalized landmarks. Stance is retained as metadata.

`clips.csv` records the selected clips, export filenames, and processing failures. `labels.csv` lists blank labels for approximately half-second windows centered on the peak extension of completed cycles. Windows at clip boundaries are shorter. The `first_frame` and `stop_frame` indexes are zero-based and the stop index is exclusive.

Have one reviewer own the definitions for `jab`, `cross`, `hook`, and `not-a-punch`. Review full clips as well as proposed windows because extension-based proposals can miss bent-arm punches. Add manually identified misses and background windows during labeling. The current export provides proposals for review. It leaves classifier training and evaluation for the labeled pilot.
