# TopTigerAI iPhone cloud pilot

Open TopTigerAI in Safari on your iPhone to upload a video from Photos and get an experimental filming suggestion. The cloud worker runs the CPU MediaPipe pose extractor. The gateway can use the built-in suggestion engine or the existing NVIDIA vLLM overlay.

## Run the cloud stack

Use a dedicated Linux host with Docker and Docker Compose 2.24.4 or newer. Point a public DNS hostname at the host and allow TCP ports 80 and 443 for Caddy to obtain and serve a certificate. Keep the API, PostgreSQL, worker metrics, and model ports private. Run the commands from the repository root.

```bash
mkdir -p models
curl --fail --location --output models/pose_landmarker_lite.task.tmp \
  https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task
echo '59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a  models/pose_landmarker_lite.task.tmp' | sha256sum --check \
  && mv models/pose_landmarker_lite.task.tmp models/pose_landmarker_lite.task
docker run --rm -it caddy:2.10.2-alpine caddy hash-password
```

Enter a unique password at the prompt. Put the resulting hash and the following values in the ignored `.env` file on the host. Keep the hash single-quoted so Compose preserves its dollar signs. Use distinct generated secrets for the database and gateway, and stick to URL-safe characters for the database password.

```dotenv
TOPTIGER_DOMAIN=pilot.example.com
TOPTIGER_PILOT_USER=pilot
TOPTIGER_PILOT_PASSWORD_HASH='<hash from Caddy>'
TOPTIGER_DB_PASSWORD=<random URL-safe secret>
TOPTIGER_GATEWAY_KEY=<different random secret>
```

```bash
docker compose -f docker-compose.yml -f docker-compose.pose.yml \
  -f deploy/cloud/docker-compose.cloud.yml up -d --build
```

For an NVIDIA host with drivers and the NVIDIA Container Toolkit installed, add `-f deploy/gpu/docker-compose.gpu.yml` before the cloud overlay. The GPU overlay uses Qwen2.5-0.5B-Instruct by default. For future serving models, set `TOPTIGER_VLLM_MODEL` in the host environment to the desired compatible model ID and size the GPU and vLLM settings for that model. vLLM selects a filming tip from an approved list. A future video model can replace the worker's analyzer while keeping the phone's upload and result API stable.

Use the cloud configuration for a small invited pilot with a shared credential. Rotate it between cohorts. Uploads and results live on the host, and the full video is available only to the API and pose worker. Safari users can delete their session from the result page. The native client requests deletion after each attempt. The cloud worker also removes expired sessions and old uploads after 24 hours. Protect the server disk and backups and restrict administrative access.

## Open in Safari

1. Open the deployed HTTPS address on your iPhone and sign in with the pilot username and password.
2. Tap the video field and pick a clip from your Photo Library. Choose the lead arm, confirm consent, and tap **Get suggestion**. Use a clip up to 60 seconds and 25 MB.
3. Read the filming suggestion. Open **Pose observations** to see how much of the clip was usable. Tap **Delete session and video** to remove the upload and start again.
4. To keep it on your Home Screen, tap **Share → Add to Home Screen** in Safari. Turn on **Open as Web App** if it appears, then tap **Add**. The Home Screen app may ask you to sign in again.

## Optional native iPhone app

On a Mac with Xcode and [XcodeGen](https://github.com/yonaskolb/XcodeGen):

```bash
cd ios
xcodegen generate
open TopTigerAI.xcodeproj
```

Select the TopTigerAI scheme and an iOS 17 or newer simulator or iPhone. For a physical iPhone, select your signing team and choose a unique bundle ID if required. In the app, enter the cloud HTTPS URL plus the pilot username and original password. Accept the upload consent, choose the lead arm, and pick an MP4 or MOV clip up to 60 seconds and 25 MB. The app displays the returned tip and reports low tracking visibility when applicable.

## Train a stronger model later

Keep training footage in a private dataset with separate permission for training. Pilot uploads are transient. Start by labeling arm-extension and return timestamps, visibility failures, and coach-reviewed suggestions. Use held-out athletes and recording sessions when comparing a new model against MediaPipe and the current suggestion engine. Track coverage and false counts as well as suggestion quality. A trained video model can then replace the pose stage or add validated observations for the suggestion stage.
