const sdk = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21';
const modelRoot = 'https://storage.googleapis.com/mediapipe-models/pose_landmarker';
export const arms = { left: [11, 13, 15], right: [12, 14, 16] };

export async function createPoseDetector(variant = 'lite') {
  const modelName = `pose_landmarker_${variant}`;
  const { FilesetResolver, PoseLandmarker } = await import(`${sdk}/vision_bundle.mjs`);
  const files = await FilesetResolver.forVisionTasks(`${sdk}/wasm`);
  return PoseLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: `${modelRoot}/${modelName}/float16/1/${modelName}.task` },
    runningMode: 'VIDEO', numPoses: 1,
    minPoseDetectionConfidence: .6, minPosePresenceConfidence: .6, minTrackingConfidence: .6,
  });
}

export function armExtension(landmarks, joints) {
  const [shoulder, elbow, wrist] = joints.map(index => landmarks?.[index]);
  if ([shoulder, elbow, wrist].some(point => !point || !(point.visibility >= .65) ||
      !Number.isFinite(point.x) || !Number.isFinite(point.y))) return null;
  const upper = Math.hypot(elbow.x - shoulder.x, elbow.y - shoulder.y);
  const lower = Math.hypot(wrist.x - elbow.x, wrist.y - elbow.y);
  if (upper < .015 || lower < .015) return null;
  return Math.min(1, Math.hypot(wrist.x - shoulder.x, wrist.y - shoulder.y) / (upper + lower));
}

export function advanceArm(arm, ratio, now, { extend = .93, reset = .82, interval = 350 } = {}) {
  if (ratio === null) arm.phase = 'waiting';
  else if (ratio <= reset) {
    if (arm.phase === 'extended') {
      arm.count += 1;
      arm.last = now;
    }
    arm.phase = 'ready';
  } else if (ratio >= extend && arm.phase === 'ready' && now - arm.last >= interval) {
    arm.phase = 'extended';
  }
}

export function bindLiveRound(isRunning) {
  const video = document.querySelector('#round-camera');
  const camera = document.querySelector('#round-camera-toggle');
  const status = document.querySelector('#round-pose-status');
  const total = document.querySelector('#round-total');
  const hands = Object.entries(arms).map(([name, joints]) => ({
    joints, display: document.querySelector('#round-' + name), count: 0,
    seen: false, phase: 'waiting', last: -Infinity,
  }));
  let stream;
  let detector;
  let generation = 0;
  let frame;

  function render() {
    for (const hand of hands) {
      const value = hand.seen ? String(hand.count) : '—';
      if (hand.display.textContent !== value) hand.display.textContent = value;
    }
    const value = hands.some(hand => hand.seen) ? String(hands.reduce((sum, hand) => sum + hand.count, 0)) : '—';
    if (total.textContent !== value) total.textContent = value;
  }

  function resetMotion() {
    for (const hand of hands) hand.phase = 'waiting';
  }

  function stop(message = 'Enable the camera for live counting.') {
    generation += 1;
    cancelAnimationFrame(frame);
    stream?.getTracks().forEach(track => track.stop());
    stream = undefined;
    video.srcObject = null;
    video.hidden = true;
    detector?.close();
    detector = undefined;
    resetMotion();
    camera.disabled = false;
    camera.textContent = 'Enable camera';
    status.textContent = message;
  }

  camera.addEventListener('click', async () => {
    if (stream) { stop(); return; }
    if (!navigator.mediaDevices?.getUserMedia) {
      status.textContent = 'Camera access requires HTTPS or localhost.';
      return;
    }
    const attempt = ++generation;
    camera.disabled = true;
    status.textContent = 'Waiting for camera access…';
    try {
      const opened = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
      if (attempt !== generation) { opened.getTracks().forEach(track => track.stop()); return; }
      stream = opened;
      stream.getVideoTracks()[0].addEventListener('ended', () => {
        if (stream === opened) stop('Camera disconnected. Re-enable it to continue.');
      });
      video.srcObject = stream;
      await video.play();
      if (attempt !== generation) return;
      video.hidden = false;
      camera.disabled = false;
      camera.textContent = 'Turn camera off';
      status.textContent = 'Loading pose tracking…';
      const loaded = await createPoseDetector();
      if (attempt !== generation) { loaded.close(); return; }
      detector = loaded;
      let lastTime = -Infinity;
      let lastVideoTime = -1;
      function track(now) {
        if (!detector) return;
        if (video.readyState >= 2 && video.currentTime !== lastVideoTime && now - lastTime >= 45) {
          if (now - lastTime > 250) resetMotion();
          lastTime = now;
          lastVideoTime = video.currentTime;
          let pose;
          try {
            pose = detector.detectForVideo(video, now).landmarks[0];
          } catch {
            stop('Pose tracking stopped. Try enabling the camera again.');
            return;
          }
          const ratios = hands.map(hand => armExtension(pose, hand.joints));
          const running = isRunning();
          const message = ratios.every(ratio => ratio !== null)
            ? (running ? 'Live pose tracking' : 'Pose ready. Start when you’re in frame.')
            : 'Step back and keep both arms in view.';
          if (status.textContent !== message) status.textContent = message;
          if (running) {
            hands.forEach((hand, index) => {
              hand.seen ||= ratios[index] !== null;
              advanceArm(hand, ratios[index], now);
            });
            render();
          }
        }
        frame = requestAnimationFrame(track);
      }
      frame = requestAnimationFrame(track);
    } catch (error) {
      if (attempt !== generation) return;
      const message = error.name === 'NotAllowedError' ? 'Allow camera access in your browser and try again.'
        : stream ? 'Pose tracking could not load. Try enabling the camera again.'
          : 'Camera unavailable. Check that it is connected and free.';
      stop(message);
    }
  });

  window.addEventListener('pagehide', () => stop());
  return {
    stop, resetMotion,
    reset() {
      resetMotion();
      for (const hand of hands) Object.assign(hand, { count: 0, seen: false, last: -Infinity });
      render();
    },
  };
}
