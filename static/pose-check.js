import { advanceArm, armExtension, arms, createPoseDetector } from './live-round.js';
import { predictThrows } from './throw-detector.js';

const SAMPLE_HZ = 20;

export function compareThrows(manual, detected, tolerance = 0.3) {
  const events = [];
  for (const hand of Object.keys(arms)) {
    const sorted = list => list.filter(mark => mark.hand === hand).sort((a, b) => a.time - b.time);
    const expected = sorted(manual);
    const actual = sorted(detected);
    let index = 0;
    for (const mark of expected) {
      while (index < actual.length && actual[index].time < mark.time - tolerance) {
        events.push({ ...actual[index++], status: 'Extra detection' });
      }
      if (index < actual.length && actual[index].time <= mark.time + tolerance) {
        events.push({ ...mark, status: 'Matched', detectionTime: actual[index++].time });
      } else {
        events.push({ ...mark, status: 'Missed' });
      }
    }
    for (const mark of actual.slice(index)) events.push({ ...mark, status: 'Extra detection' });
  }
  return events.sort((a, b) => a.time - b.time);
}

function ratiosFromReview({ keypoints, sampleHz }) {
  return keypoints.map((frame, index) => {
    const landmarks = frame?.map(([x, y, , visibility]) => ({ x, y, visibility }));
    return { time: index / sampleHz,
      left: armExtension(landmarks, arms.left), right: armExtension(landmarks, arms.right) };
  });
}

export function testThresholds(samples, marks, tolerance = .3) {
  let best;
  function trial(settings) {
    const detected = [];
    for (const hand of Object.keys(arms)) {
      const arm = { count: 0, phase: 'waiting', last: -Infinity };
      for (const sample of samples) {
        const count = arm.count;
        advanceArm(arm, sample[hand], sample.time * 1000, settings);
        if (arm.count > count) detected.push({ hand, time: sample.time });
      }
    }
    const matched = compareThrows(marks, detected, tolerance).filter(event => event.status === 'Matched').length;
    return { settings, matched, detected, f1: 2 * matched / (marks.length + detected.length || 1) };
  }
  const baseline = trial({ extend: .93, reset: .82, interval: 350 });
  best = baseline;
  for (const extend of [.87, .90, .93, .96]) {
    for (const reset of [.75, .80, .82, .85]) {
      for (const interval of [250, 350, 450]) {
        const candidate = trial({ extend, reset, interval });
        if (candidate.f1 > best.f1) best = candidate;
      }
    }
  }
  return { baseline, best };
}

function waitForVideo(video, event, action, signal) {
  return new Promise((resolve, reject) => {
    function finish(error) {
      clearTimeout(timeout);
      video.removeEventListener(event, success);
      video.removeEventListener('error', failed);
      signal.removeEventListener('abort', aborted);
      if (error) reject(error);
      else resolve();
    }
    const success = () => finish();
    const failed = () => finish(new Error('This video could not be decoded.'));
    const aborted = () => finish(signal.reason);
    const timeout = setTimeout(() => finish(new Error('Video decoding timed out.')), 10000);
    if (signal.aborted) { aborted(); return; }
    video.addEventListener(event, success);
    video.addEventListener('error', failed);
    signal.addEventListener('abort', aborted);
    action();
  });
}

async function analyzeClip(url, progress, signal, variant = 'lite') {
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.preload = 'auto';
  const detected = [];
  const keypoints = [];
  const hands = Object.entries(arms).map(([hand, joints]) => ({
    hand, joints, phase: 'waiting', last: -Infinity, count: 0, visible: 0,
  }));
  let detector;
  try {
    await waitForVideo(video, 'loadeddata', () => { video.src = url; }, signal);
    detector = await createPoseDetector(variant);
    const started = performance.now();
    let frames = 0;
    for (let frame = 0; frame / SAMPLE_HZ < video.duration; frame += 1) {
      signal.throwIfAborted();
      const time = frame / SAMPLE_HZ;
      const timestamp = frame * (1000 / SAMPLE_HZ);
      if (frame > 0) await waitForVideo(video, 'seeked', () => { video.currentTime = time; }, signal);
      const pose = detector.detectForVideo(video, timestamp).landmarks[0];
      keypoints.push(pose?.map(({ x, y, z, visibility }) => [x, y, z, visibility]) ?? null);
      for (const arm of hands) {
        const ratio = armExtension(pose, arm.joints);
        if (ratio !== null) arm.visible += 1;
        const before = arm.count;
        advanceArm(arm, ratio, timestamp);
        if (arm.count > before) detected.push({ hand: arm.hand, time });
      }
      frames += 1;
      if (frame % 10 === 0) progress(Math.floor(100 * time / video.duration));
    }
    return { detected, keypoints, model: `mediapipe-${variant}-float16-v1`,
      processingSeconds: (performance.now() - started) / 1000,
      sampleHz: SAMPLE_HZ, width: video.videoWidth, height: video.videoHeight,
      coverage: hands.map(arm => `${arm.hand} ${Math.round(100 * arm.visible / frames)}%`) };
  } finally {
    detector?.close();
    video.removeAttribute('src');
    video.load();
  }
}

function feedbackStore(mode, operation) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('toptiger-throw-review', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('reviews', { keyPath: 'clipId' });
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const transaction = db.transaction('reviews', mode);
      const request = operation(transaction.objectStore('reviews'));
      transaction.oncomplete = () => { db.close(); resolve(request.result); };
      transaction.onabort = () => { db.close(); reject(transaction.error); };
    };
  });
}

const clipId = file => JSON.stringify([file.name, file.size, file.lastModified]);

function bindReview() {
  const get = id => document.getElementById(id);
  const clip = get('clip');
  const preview = get('clip-preview');
  const sampleTime = get('sample-time');
  let pendingSample;
  const status = get('clip-status');
  const reviewed = get('reviewed');
  const run = get('run');
  const matchWindow = get('match-window');
  const detectorSelect = get('prediction-detector');
  const marks = [];
  let url;
  let controller;
  let analysis;
  let fullAnalysis;
  let trainedDetections;
  let preferredDetector = 'trained-v1';
  let comparisonController;
  const compareButton = get('compare-models');
  const compareStatus = get('compare-status');

  async function refreshHistory() {
    const count = await feedbackStore('readonly', store => store.count());
    get('history-status').textContent = `${count} reviewed ${count === 1 ? 'clip' : 'clips'} on this device.`;
    get('export').disabled = count === 0;
  }

  refreshHistory().catch(() => { get('history-status').textContent = 'Local feedback storage is unavailable.'; });

  function renderMarks() {
    reviewed.checked = false;
    get('results').hidden = true;
    get('marks').replaceChildren(...marks.map(mark => {
      const row = document.createElement('li');
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'secondary';
      remove.textContent = `Remove ${mark.hand} ${mark.type} at ${mark.time.toFixed(2)} s`;
      remove.onclick = () => {
        marks.splice(marks.indexOf(mark), 1);
        renderMarks();
      };
      row.append(remove);
      return row;
    }));
  }

  clip.addEventListener('change', () => {
    pendingSample = undefined;
    controller?.abort();
    comparisonController?.abort();
    comparisonController = undefined;
    fullAnalysis = undefined;
    trainedDetections = undefined;
    preferredDetector = 'trained-v1';
    compareStatus.textContent = '';
    compareButton.disabled = false;
    analysis = undefined;
    if (url) URL.revokeObjectURL(url);
    url = undefined;
    preview.removeAttribute('src');
    preview.load();
    preview.hidden = true;
    get('marking').hidden = true;
    get('detected-count').hidden = true;
    get('verdict').value = '';
    get('save-status').textContent = '';
    run.hidden = true;
    marks.length = 0;
    renderMarks();
    status.textContent = '';
    const file = clip.files[0];
    if (!file) return;
    url = URL.createObjectURL(file);
    preview.src = url;
    const selectedUrl = url;
    feedbackStore('readonly', store => store.get(clipId(file))).then(saved => {
      if (!saved || url !== selectedUrl || marks.length || reviewed.checked) return;
      marks.push(...saved.manual);
      renderMarks();
      get('verdict').value = saved.verdict;
      get('person').value = saved.personId;
      fullAnalysis ??= saved.fullAnalysis;
      if (saved.predictionDetector === 'extension-rule' && saved.trainedDetections) {
        preferredDetector = 'extension-rule';
      }
      if ([...matchWindow.options].some(option => Number(option.value) === saved.matchWindowSeconds)) {
        matchWindow.value = String(saved.matchWindowSeconds);
      }
      reviewed.checked = true;
      renderPrediction();
      renderResults();
    }).catch(() => {});
  });

  preview.addEventListener('loadedmetadata', () => {
    if (!Number.isFinite(preview.duration) || preview.duration <= 0 || preview.duration > 60) {
      status.textContent = 'Choose a playable clip up to 60 seconds.';
      return;
    }
    preview.hidden = false;
    sampleTime.value = '0.00 s';
    get('marking').hidden = false;
    void runAnalysis();
  });
  preview.addEventListener('error', () => {
    status.textContent = 'This video could not be opened by the browser. Try an MP4 or WebM.';
  });

  function stepSample(direction) {
    if (preview.hidden) return;
    preview.pause();
    const position = pendingSample ?? preview.currentTime;
    const index = Math.round(position * SAMPLE_HZ) + direction;
    pendingSample = Math.min(preview.duration, Math.max(0, index / SAMPLE_HZ));
    preview.currentTime = pendingSample;
    sampleTime.value = `${pendingSample.toFixed(2)} s`;
  }

  get('previous-sample').addEventListener('click', () => stepSample(-1));
  get('next-sample').addEventListener('click', () => stepSample(1));
  preview.addEventListener('seeked', () => { pendingSample = undefined; });
  preview.addEventListener('timeupdate', () => {
    sampleTime.value = `${(pendingSample ?? preview.currentTime).toFixed(2)} s`;
  });

  for (const hand of Object.keys(arms)) {
    get('mark-' + hand).addEventListener('click', () => {
      preview.pause();
      if (!marks.some(mark => mark.hand === hand && Math.abs(mark.time - preview.currentTime) < .05)) {
        marks.push({ hand, time: preview.currentTime, type: get('punch-type').value });
        marks.sort((a, b) => a.time - b.time);
      }
      renderMarks();
    });
  }
  reviewed.addEventListener('change', renderResults);
  matchWindow.addEventListener('change', renderResults);
  detectorSelect.addEventListener('change', () => {
    preferredDetector = detectorSelect.value;
    renderPrediction();
    renderResults();
  });
  run.addEventListener('click', runAnalysis);

  async function runAnalysis() {
    if (!url || (controller && !controller.signal.aborted)) return;
    const attempt = new AbortController();
    controller = attempt;
    run.hidden = true;
    get('results').hidden = true;
    status.textContent = 'Loading the local pose model…';
    try {
      const result = await analyzeClip(url, percent => {
        status.textContent = `Analyzing on this device… ${percent}%`;
      }, attempt.signal);
      attempt.signal.throwIfAborted();
      status.textContent = 'Running the trained throw detector…';
      let trained;
      try {
        const response = await fetch('./throw-detector-v1.json', { signal: attempt.signal });
        if (!response.ok) throw new Error('Weights could not be loaded.');
        trained = predictThrows(result, await response.json());
      } catch (error) {
        attempt.signal.throwIfAborted();
        console.warn('Using the original throw counter because trained prediction failed.', error);
      }
      attempt.signal.throwIfAborted();
      analysis = result;
      trainedDetections = trained;
      renderPrediction();
      status.textContent = trained ? 'Analysis complete.' : 'Trained prediction unavailable. Showing the original counter.';
      run.hidden = Boolean(trained);
      renderResults();
    } catch (error) {
      if (!attempt.signal.aborted) {
        status.textContent = `Analysis stopped. ${error.message || 'Try another video or check your connection.'}`;
        run.hidden = false;
      }
    } finally {
      if (controller === attempt) controller = undefined;
    }
  }

  function activeDetector() {
    return trainedDetections && preferredDetector === 'trained-v1' ? 'trained-v1' : 'extension-rule';
  }

  function activePredictions() {
    return activeDetector() === 'trained-v1' ? trainedDetections : analysis.detected;
  }

  function renderPrediction() {
    if (!analysis) return;
    const predictions = activePredictions();
    detectorSelect.options[0].disabled = !trainedDetections;
    detectorSelect.value = activeDetector();
    get('detected-total').textContent = predictions.length;
    for (const hand of Object.keys(arms)) {
      get('detected-' + hand).textContent = predictions.filter(event => event.hand === hand).length;
    }
    get('detected-count').hidden = false;
  }

  function renderResults() {
      get('experiment-result').textContent = '';
      get('results').hidden = !analysis || !reviewed.checked;
      if (get('results').hidden) return;
      const predictions = activePredictions();
      const events = compareThrows(marks, predictions, Number(matchWindow.value));
      renderModelScores();
      renderTrainedScores();
      const matched = events.filter(event => event.status === 'Matched').length;
      const percent = denominator => denominator ? `${Math.round(100 * matched / denominator)}%` : '—';
      const detected = predictions.length;
      const types = ['jab', 'cross', 'hook', 'uppercut'].map(type => `${type} ${marks.filter(mark => mark.type === type).length}`);
      get('score').textContent = `${detected} detected · ${marks.length} marked · ${matched} matched · ${marks.length - matched} missed · ${detected - matched} extra. Precision ${percent(detected)} · Recall ${percent(marks.length)}. Your labels: ${types.join(' · ')}.`;
      get('coverage').textContent = 'Usable arm tracking: ' + analysis.coverage.join(' · ');
      const samples = ratiosFromReview(analysis);
      const untracked = events.filter(event => event.status === 'Missed' && !samples.some(sample =>
        Math.abs(sample.time - event.time) <= .3 && sample[event.hand] !== null));
      get('miss-coverage').textContent = `${untracked.length} missed throws had no usable arm tracking within 0.3 s of your mark (${untracked.filter(event => event.hand === 'left').length} left, ${untracked.filter(event => event.hand === 'right').length} right).`;
      get('experiment').disabled = marks.length === 0;
      get('events').replaceChildren(...events.map(event => {
        const row = document.createElement('li');
        const jump = document.createElement('button');
        jump.type = 'button';
        jump.className = 'secondary';
        jump.textContent = `${event.status} · ${event.hand} · ${event.time.toFixed(2)} s`;
        jump.onclick = () => { preview.pause(); preview.currentTime = event.time; preview.focus(); };
        row.append(jump);
        return row;
      }));
  }

  function renderModelScores() {
    const list = get('model-scores');
    list.hidden = !fullAnalysis;
    if (!fullAnalysis) return;
    list.replaceChildren(...[['Lite', analysis], ['Full', fullAnalysis]].map(([label, result]) => {
      const matched = compareThrows(marks, result.detected, Number(matchWindow.value))
        .filter(event => event.status === 'Matched').length;
      const percentage = total => total ? `${Math.round(100 * matched / total)}%` : '—';
      const row = document.createElement('li');
      row.textContent = `${label} · ${matched} matched · ${marks.length - matched} missed · ${result.detected.length - matched} extra · Precision ${percentage(result.detected.length)} · Recall ${percentage(marks.length)} · Tracking ${result.coverage.join(', ')} · ${result.processingSeconds.toFixed(1)} s processing`;
      return row;
    }));
  }

  function renderTrainedScores() {
    const list = get('trained-scores');
    list.hidden = !trainedDetections;
    if (!trainedDetections) return;
    list.replaceChildren(...[['Trained detector v1', trainedDetections], ['Original counter', analysis.detected]]
      .map(([label, detections]) => {
        const matched = compareThrows(marks, detections, Number(matchWindow.value))
          .filter(event => event.status === 'Matched').length;
        const row = document.createElement('li');
        row.textContent = `${label} · ${detections.length} detected · ${matched} matched · ${marks.length - matched} missed · ${detections.length - matched} extra`;
        return row;
      }));
  }

  compareButton.addEventListener('click', async () => {
    if (!analysis || !reviewed.checked || comparisonController) return;
    const attempt = new AbortController();
    comparisonController = attempt;
    compareButton.disabled = true;
    compareStatus.textContent = 'Loading MediaPipe Full…';
    try {
      const result = await analyzeClip(url, percent => {
        compareStatus.textContent = `Analyzing with MediaPipe Full… ${percent}%`;
      }, attempt.signal, 'full');
      attempt.signal.throwIfAborted();
      fullAnalysis = result;
      renderModelScores();
      compareStatus.textContent = 'Comparison complete. Save feedback to keep both runs.';
    } catch {
      if (!attempt.signal.aborted) compareStatus.textContent = 'MediaPipe Full analysis stopped. Try again.';
    } finally {
      if (comparisonController === attempt) {
        comparisonController = undefined;
        compareButton.disabled = false;
      }
    }
  });

  get('experiment').addEventListener('click', () => {
    if (!analysis || !reviewed.checked || !marks.length) return;
    const { baseline, best } = testThresholds(ratiosFromReview(analysis), marks, Number(matchWindow.value));
    const summary = trial => `${trial.matched} matched, ${marks.length - trial.matched} missed, ${trial.detected.length - trial.matched} extra`;
    const { extend, reset, interval } = best.settings;
    get('experiment-result').textContent = `Current thresholds: ${summary(baseline)}. Best trial: ${summary(best)}. Extension ${extend}, return ${reset}, minimum gap ${interval} ms. These settings were tested on this clip. The live counter still uses its current settings.`;
  });

  get('save').addEventListener('click', async () => {
    const verdict = get('verdict').value;
    const personId = get('person').value.trim();
    const message = get('save-status');
    if (!verdict || !personId) { message.textContent = 'Choose a verdict and enter a person ID.'; return; }
    if (!analysis || !reviewed.checked) return;
    const file = clip.files[0];
    const record = {
      clipId: clipId(file),
      clipName: file.name, personId, verdict, duration: preview.duration,
      reviewedAt: new Date().toISOString(), manual: marks.slice(), ...analysis,
      matchWindowSeconds: Number(matchWindow.value), ...(fullAnalysis && { fullAnalysis }),
      predictionDetector: activeDetector(),
      ...(trainedDetections && { trainedDetections }),
    };
    try {
      await feedbackStore('readwrite', store => store.put(record));
      message.textContent = 'Feedback saved. Reviewing this clip again updates its saved entry.';
      await refreshHistory();
    } catch { message.textContent = 'Feedback could not be saved. Check your browser storage.'; }
  });

  get('export').addEventListener('click', async () => {
    try {
      const reviews = await feedbackStore('readonly', store => store.getAll());
      const data = new Blob([JSON.stringify({ schemaVersion: 1, reviews })], { type: 'application/json' });
      const download = URL.createObjectURL(data);
      const link = document.createElement('a');
      link.href = download;
      link.download = 'toptiger-throw-reviews.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(download), 1000);
    } catch { get('history-status').textContent = 'The saved reviews could not be exported.'; }
  });
}

if (typeof document !== 'undefined') bindReview();
