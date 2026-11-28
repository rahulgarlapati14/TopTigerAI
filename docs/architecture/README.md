# TopTigerAI architecture

The application has four layers. This map keeps the current Docker commands and Python entry points working while giving each layer a separate place to document its interfaces and decisions.

| Layer | Code | Guide |
| --- | --- | --- |
| UI | `static/` and `ios/` | [UI](ui.md) |
| API and workflows | `app/main.py` and `app/worker.py` | [API and workflows](api-workflows.md) |
| Database and storage | `app/db.py` and the Compose volumes | [Database](database.md) |
| Model serving | `app/pose_analysis.py`, `app/inference_gateway.py`, and `deploy/gpu/` | [Model serving](model-serving.md) |

An upload creates a session and queues a job. A worker leases that job, reads the video from private storage, and extracts pose observations. The inference gateway can select a filming tip from those observations. The worker saves the result and the UI polls for completion.

The video job is the unit of orchestration. A future feedback agent can make a bounded decision within that job, such as choosing whether the available observations support a movement estimate or only a filming suggestion. The current implementation uses a fixed sequence of steps. Add separate agent steps when each has a distinct decision and a result the application can evaluate.
