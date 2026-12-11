const element = id => document.getElementById(id);
const form = element('upload-form');
const fields = element('upload-fields');
const status = element('status');
const remove = element('delete');
const byteLimit = { clip: 25, round: 250 };
const videoTypes = new Map([['mp4', 'video/mp4'], ['mov', 'video/quicktime'], ['webm', 'video/webm']]);
let session;
let pollTimer;

const videoInput = element('video');
const clipSelection = element('clip-selection');
const analyzeSubmit = element('analyze-submit');
const videoActions = element('video-actions');
const newReview = element('new-review');
const reviewVideo = element('review-video');
const timeline = element('review-timeline');
const stats = element('review-stats');
const reviewMode = element('review-mode');
const stopSharing = element('stop-sharing');
let uploading = false;

function updateClipSelection() {
  const clip = videoInput.files[0];
  clipSelection.textContent = clip?.name ?? '';
  analyzeSubmit.disabled = !clip;
  form.hidden = Boolean(session) || !clip;
}

element('record-video').addEventListener('click', () => {
  videoInput.setAttribute('capture', 'environment');
  videoInput.click();
});
element('choose-video').addEventListener('click', () => {
  videoInput.removeAttribute('capture');
  videoInput.click();
});
videoInput.addEventListener('change', () => {
  for (const id of ['consent', 'share-review', 'share-leaderboard']) element(id).checked = false;
  status.textContent = '';
  updateClipSelection();
});
reviewMode.addEventListener('change', () => {
  element('leaderboard-option').hidden = reviewMode.value !== 'round';
});

function clipDuration(file) {
  return new Promise(resolve => {
    const video = document.createElement('video');
    const url = URL.createObjectURL(file);
    const timer = setTimeout(() => finish(null), 3000);

    function finish(duration) {
      clearTimeout(timer);
      video.onloadedmetadata = video.onerror = null;
      video.removeAttribute('src');
      video.load();
      URL.revokeObjectURL(url);
      resolve(duration);
    }

    video.preload = 'metadata';
    video.onloadedmetadata = () => finish(video.duration);
    video.onerror = () => finish(null);
    video.src = url;
  });
}

async function request(path, options = {}) {
  const headers = { ...options.headers, 'X-TopTiger-Request': '1' };
  const response = await fetch(path, { ...options, headers, cache: 'no-store' });
  if (response.ok || (options.method === 'DELETE' && response.status === 404)) return response;
  if (response.status === 401) throw Object.assign(Error('Your access has expired. Sign in again to continue.'), { status: 401 });
  if (response.status === 413) throw Error('This video exceeds the size limit for the selected recording mode.');
  if (response.status === 415) throw Error('Choose a playable MP4, MOV or WebM clip.');
  if (response.status === 404) throw Object.assign(Error('This session is no longer available.'), { status: 404 });
  throw Error('The server couldn’t complete the request. Try again.');
}

function sessionRequest(method, suffix = '', body) {
  return request('/api/sessions/' + session.session_id + suffix, {
    method, body,
  });
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (fields.disabled || session) return;

  const file = element('video').files[0];
  const extension = file?.name.split('.').pop().toLowerCase();
  const mime = videoTypes.get(extension);
  if (!mime) {
    status.textContent = 'Choose an MP4, MOV or WebM clip.';
    return;
  }
  const maxMb = byteLimit[reviewMode.value];
  if (!file.size || file.size > maxMb * 1024 * 1024) {
    status.textContent = 'Choose a nonempty clip up to ' + maxMb + ' MB.';
    return;
  }

  fields.disabled = true;
  uploading = true;
  videoActions.hidden = true;
  status.textContent = 'Checking video…';
  try {
    const duration = await clipDuration(file);
    const maxSeconds = reviewMode.value === 'round' ? 180 : 60;
    if (Number.isFinite(duration) && duration > maxSeconds) {
      throw Error(`Trim this clip to ${maxSeconds} seconds or less in Photos, then choose it again.`);
    }
    status.textContent = 'Uploading video…';
    const created = await request('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        station_id: new URLSearchParams(location.search).get('station') || 'demo-station',
        consent: element('consent').checked,
        lead_arm: element('lead-arm').value,
        mode: reviewMode.value,
        share_with_coach: element('share-review').checked,
        enter_leaderboard: reviewMode.value === 'round' && element('share-leaderboard').checked,
      }),
    });
    session = await created.json();
    const body = new FormData();
    body.append('video', file.slice(0, file.size, mime), 'clip.' + extension);
    await sessionRequest('POST', '/video', body);
    status.textContent = 'Video uploaded. Waiting for analysis…';
    await checkStatus();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    uploading = false;
    remove.hidden = !session;
    newReview.hidden = !session;
    fields.disabled = Boolean(session);
    updateClipSelection();
    videoActions.hidden = Boolean(session);
  }
});

function showResult(result, job) {
  renderSummary(result, job);
  element('result').hidden = false;
  element('observations').closest('details').hidden = result.analysis_type !== 'experimental_pose_extension_v1';
  if (result.analysis_type !== 'experimental_pose_extension_v1') {
    status.textContent = 'Video received. The server’s pose analysis is disabled.';
    return;
  }
  const poorQuality = result.round_summary && result.round_summary.quality !== 'estimated';
  element('tip').textContent = poorQuality ? '' : result.experimental_feedback || 'A filming suggestion is temporarily unavailable.';
  const source = result.feedback_backend === 'vllm' ? 'AI-selected tip' : 'Built-in pilot feedback';
  element('source').textContent = !poorQuality && result.experimental_feedback ? source + ' · Experimental' : '';
  const coverage = Math.round(result.usable_frame_fraction * 100);
  const cycles = result.extension_cycle_candidates === null
    ? 'Visibility was too low to estimate movement cycles.'
    : result.extension_cycle_candidates + ' candidate arm extension and return cycles.';
  element('observations').textContent = [
    coverage + '% of sampled frames had usable lead-arm landmarks.',
    cycles,
    'Tracking estimates require coach review for technique assessment.',
  ].join('\n');
  status.textContent = 'Analysis complete. You can delete the video and session below.';
  if (!element('training').hidden) element('result-title').focus();
}

export async function restoreReview() {
  if (session) return;
  try {
    const response = await request('/api/sessions/current');
    const active = await response.json();
    if (!active.session_id || session || fields.disabled) return;
    openReview(active);
  } catch (error) {
    status.textContent = error.message;
  }
}

async function checkStatus() {
  const current = session;
  if (!current) return;
  try {
    const response = await sessionRequest('GET');
    const job = await response.json();
    if (session !== current) return;
    stopSharing.hidden = !job.shared;
    if (job.status === 'created') {
      status.textContent = 'No video was received. Delete this session to start a new review.';
      return;
    }
    if (job.status === 'completed') {
      showResult(job.result ?? {}, job);
      fetchNotes(job.session_id, element('member-coach-notes'), reviewVideo, () => session === current);
      refreshReviewHistory();
      return;
    }
    if (job.status === 'failed') {
      status.textContent = 'Analysis failed. Try another playable clip within the selected time limit.';
      return;
    }
    status.textContent = job.status === 'processing' ? 'Analyzing your video…' :
      job.result ? 'Analysis will retry shortly…' : 'Video uploaded. Waiting for analysis…';
  } catch (error) {
    if (session !== current) return;
    if (error.status === 401 || error.status === 404) {
      status.textContent = error.message;
      return;
    }
    status.textContent = error.message + ' Checking again shortly…';
  }
  pollTimer = setTimeout(checkStatus, 2000);
}

newReview.addEventListener('click', () => {
  clearReview();
  refreshReviewHistory();
});

remove.addEventListener('click', async () => {
  remove.disabled = true;
  newReview.disabled = true;
  try {
    await sessionRequest('DELETE');
    clearReview();
    status.textContent = 'Session deleted. Choose another clip whenever you’re ready.';
    refreshReviewHistory();
  } catch {
    status.textContent = 'Couldn’t delete this session. Try again.';
  } finally {
    remove.disabled = false;
    newReview.disabled = false;
  }
});

function renderSummary(result, job) {
  const summary = result.round_summary;
  const estimated = summary?.quality === 'estimated';
  element('review-quality').textContent = estimated ? 'Estimated extension cycles. Punch types are not classified.'
    : summary?.quality === 'too_dark' ? 'Too dark to count. Re-record with light facing you.'
      : summary ? 'Both arms weren’t visible enough. Re-record with both shoulders, elbows, and hands in frame.'
        : 'Both-hand estimates are unavailable for this review.';
  stats.replaceChildren();
  stats.hidden = !estimated;
  if (estimated) {
    for (const [label, value] of [['Total movements', summary.total], ['Movements per minute', summary.per_minute],
      ['Left hand', summary.left], ['Right hand', summary.right]]) {
      const tile = document.createElement('div');
      const title = document.createElement('dt');
      const number = document.createElement('dd');
      title.textContent = label;
      number.textContent = value;
      tile.append(title, number);
      stats.append(tile);
    }
  }
  reviewVideo.hidden = !job.video_available;
  if (job.video_available) reviewVideo.src = '/api/sessions/' + job.session_id + '/video';
  timeline.replaceChildren();
  timeline.hidden = !(job.video_available && estimated && summary.events.length);
  if (!timeline.hidden) {
    for (const event of summary.events) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = event.time.toFixed(1) + ' s · ' + event.hand;
      button.addEventListener('click', () => { reviewVideo.currentTime = event.time; });
      timeline.append(button);
    }
  }
}

function clearReview() {
  clearTimeout(pollTimer);
  session = undefined;
  reviewVideo.pause();
  reviewVideo.removeAttribute('src');
  reviewVideo.load();
  for (const id of ['tip', 'source', 'observations']) element(id).textContent = '';
  form.reset();
  element('leaderboard-option').hidden = true;
  element('member-coach-notes').hidden = true;
  stopSharing.hidden = true;
  updateClipSelection();
  videoActions.hidden = false;
  remove.hidden = newReview.hidden = element('result').hidden = true;
  fields.disabled = false;
  status.textContent = '';
}

function openReview(active) {
  clearReview();
  session = active;
  form.hidden = fields.disabled = videoActions.hidden = true;
  remove.hidden = newReview.hidden = false;
  checkStatus();
}

const dayMillis = 86400000;
function localDay(date) {
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / dayMillis;
}

function showHistory(rows) {
  const list = element('review-history');
  const weekList = element('review-weeks');
  const bests = element('review-bests');
  list.replaceChildren();
  weekList.replaceChildren();
  const days = new Set();
  const weeks = new Map();
  let bestTotal = 0;
  let bestPace = 0;
  for (const row of rows) {
    const date = new Date(row.created_at);
    const summary = row.summary;
    const estimated = summary?.quality === 'estimated';
    const entry = document.createElement('li');
    const button = document.createElement('button');
    button.className = 'secondary';
    button.type = 'button';
    const label = row.mode === 'round' ? 'Round' : 'Clip';
    button.textContent = date.toLocaleDateString() + ' · ' + label + ' · ' +
      (estimated ? summary.total + ' estimated movements' : row.status);
    button.addEventListener('click', () => {
      if (!uploading && !remove.disabled) openReview(row);
    });
    entry.append(button);
    list.append(entry);
    if (!estimated) continue;
    const day = localDay(date);
    days.add(day);
    const monday = day - (date.getDay() + 6) % 7;
    const week = weeks.get(monday) ?? { total: 0, pace: 0, sessions: 0 };
    week.total += summary.total;
    week.pace += summary.per_minute;
    week.sessions += 1;
    weeks.set(monday, week);
    bestTotal = Math.max(bestTotal, summary.total);
    bestPace = Math.max(bestPace, summary.per_minute);
  }
  for (const [monday, week] of weeks) {
    const line = document.createElement('li');
    const date = new Date(monday * dayMillis).toLocaleDateString(undefined, {
      month: 'short', day: 'numeric', timeZone: 'UTC',
    });
    line.textContent = 'Week of ' + date + ' · ' + week.total + ' movements · ' +
      (week.pace / week.sessions).toFixed(1) + '/min avg.';
    weekList.append(line);
  }
  let day = localDay(new Date());
  if (!days.has(day)) day -= 1;
  let streak = 0;
  while (days.has(day - streak)) streak += 1;
  bests.textContent = days.size
    ? 'Best of recent reviews: ' + bestTotal + ' movements · ' + bestPace + '/min · ' + streak + '-day streak'
    : rows.length ? 'Personal bests appear after your first review with usable estimates.' : 'No reviews yet.';
}

export async function refreshReviewHistory() {
  try {
    const response = await request('/api/sessions/history');
    showHistory(await response.json());
  } catch {
    element('review-bests').textContent = 'Couldn’t load review history.';
  }
}

stopSharing.addEventListener('click', async () => {
  const active = session;
  stopSharing.disabled = true;
  try {
    await sessionRequest('POST', '/stop-sharing');
    if (session === active) {
      stopSharing.hidden = true;
      status.textContent = 'Coach sharing and leaderboard entry removed.';
    }
  } catch {
    status.textContent = 'Couldn’t stop sharing. Try again.';
  } finally {
    stopSharing.disabled = false;
  }
});

const coachVideo = element('coach-video');
const coachForm = element('coach-note-form');
const coachStatus = element('coach-status');
let selectedCoachReview;

async function fetchNotes(id, container, player, stillCurrent) {
  try {
    const response = await request('/api/sessions/' + id + '/notes');
    const notes = await response.json();
    if (!stillCurrent()) return;
    container.replaceChildren();
    container.hidden = !notes.length;
    for (const note of notes) {
      const li = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = note.time_seconds.toFixed(1) + ' s';
      button.disabled = player.hidden;
      button.addEventListener('click', () => { player.currentTime = note.time_seconds; });
      li.append(button, document.createTextNode(' ' + (note.flagged ? 'Flag · ' : '') + note.note));
      container.append(li);
    }
  } catch {
    if (stillCurrent()) container.hidden = true;
  }
}

export async function loadGymReviews(coach) {
  const board = element('leaderboard');
  try {
    const response = await request('/api/sessions/leaderboard');
    const rankings = await response.json();
    board.replaceChildren();
    if (!rankings.length) {
      const empty = document.createElement('li');
      empty.textContent = 'No public round scores yet.';
      board.append(empty);
    }
    for (const [index, entry] of rankings.entries()) {
      const row = document.createElement('li');
      row.textContent = (index + 1) + '. ' + entry.ring_name + ' · ' + entry.total + ' estimated movements';
      board.append(row);
    }
  } catch {
    board.textContent = 'Leaderboard unavailable.';
  }
  if (!coach) return;
  const list = element('coach-reviews');
  try {
    const response = await request('/api/sessions/coach');
    const rows = await response.json();
    list.replaceChildren();
    coachStatus.textContent = rows.length ? '' : 'No member-shared clips yet.';
    for (const row of rows) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = row.member + ' · ' + new Date(row.created_at).toLocaleDateString();
      button.addEventListener('click', () => {
        selectedCoachReview = row.session_id;
        coachVideo.src = '/api/sessions/' + row.session_id + '/video';
        coachVideo.hidden = coachForm.hidden = false;
        coachForm.reset();
        fetchNotes(row.session_id, element('coach-notes'), coachVideo, () => selectedCoachReview === row.session_id);
      });
      item.append(button);
      list.append(item);
    }
  } catch {
    coachStatus.textContent = 'Shared reviews unavailable.';
  }
}

coachForm.addEventListener('submit', async event => {
  event.preventDefault();
  const id = selectedCoachReview;
  const submit = coachForm.querySelector('button');
  if (submit.disabled) return;
  submit.disabled = true;
  try {
    await request('/api/sessions/' + id + '/notes', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ time_seconds: coachVideo.currentTime, note: element('coach-note').value,
        flagged: element('coach-flag').checked }),
    });
    if (selectedCoachReview === id) {
      coachForm.reset();
      coachStatus.textContent = 'Coach note saved.';
      fetchNotes(id, element('coach-notes'), coachVideo, () => selectedCoachReview === id);
    }
  } catch {
    coachStatus.textContent = 'Couldn’t save the note.';
  } finally {
    submit.disabled = false;
  }
});

const pushButton = element('review-push-button');
const pushStatus = element('review-push-status');
let pushRegistration;
let pushConfig;
let pushSubscription;

export async function loadPushSettings() {
  if (pushConfig || !('serviceWorker' in navigator) || !('PushManager' in window)) return;
  try {
    const response = await request('/api/auth/push');
    const config = await response.json();
    if (!config.public_key) return;
    await navigator.serviceWorker.register('/push-worker.js');
    pushRegistration = await navigator.serviceWorker.ready;
    pushSubscription = await pushRegistration.pushManager.getSubscription();
    pushConfig = config;
    pushButton.textContent = config.enabled ? 'Turn off review notifications' : 'Notify me when reviews finish';
    element('review-push-controls').hidden = false;
  } catch {
    element('review-push-controls').hidden = true;
  }
}

pushButton.addEventListener('click', async () => {
  if (pushButton.disabled || !pushConfig) return;
  pushButton.disabled = true;
  try {
    if (pushConfig.enabled) {
      await request('/api/auth/push', { method: 'DELETE' });
      pushConfig.enabled = false;
      pushButton.textContent = 'Notify me when reviews finish';
      pushStatus.textContent = 'Review notifications are off.';
    } else {
      const publicKey = pushConfig.public_key.replace(/-/g, '+').replace(/_/g, '/');
      pushSubscription ??= await pushRegistration.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: Uint8Array.from(atob(publicKey), char => char.charCodeAt(0)),
      });
      await request('/api/auth/push', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(pushSubscription.toJSON()),
      });
      pushConfig.enabled = true;
      pushButton.textContent = 'Turn off review notifications';
      pushStatus.textContent = 'Review notifications are on for this sign-in.';
    }
  } catch {
    pushStatus.textContent = "Couldn’t change notifications. Check this browser’s notification settings.";
  } finally {
    pushButton.disabled = false;
  }
});
