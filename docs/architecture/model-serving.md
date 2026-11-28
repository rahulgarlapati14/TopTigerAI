# Model serving

`app/pose_analysis.py` decodes clips and estimates movement from MediaPipe landmarks. `app/inference_gateway.py` receives bounded pose statistics and returns a filming suggestion using the CPU demo backend or vLLM. The text model receives pose statistics. The video stays with the API and pose worker.

The [pose setup guide](../windows-video-analysis.md) covers the worker and model asset. The GPU overlays in `deploy/gpu/` keep the model server on the internal network. Training and evaluation happen separately. A validated checkpoint can be integrated at the appropriate inference stage while keeping the session API stable.
