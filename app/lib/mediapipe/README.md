# MediaPipe Pose Landmarker (self-hosted)

Used by the camera form check (mod/wc-form.js, v1.23.84). Loaded only when a user opens the camera screen.
Pose detection runs entirely in the browser on the user's device; no video, frames or images are sent anywhere.

- `vision_bundle.js`, `wasm/vision_wasm_internal.js`, `wasm/vision_wasm_internal.wasm`: @mediapipe/tasks-vision 1.4.0 (npm), unmodified except the sourceMappingURL comment removed. Licence: Apache License 2.0 (LICENSE, NOTICE).
- `pose_landmarker_lite.task`: MediaPipe Pose Landmarker (lite, float16) model from https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task . Licence: Apache License 2.0 (per the MediaPipe Pose Landmarker model card).

Copyright Google LLC. Licensed under the Apache License, Version 2.0 (see LICENSE).
