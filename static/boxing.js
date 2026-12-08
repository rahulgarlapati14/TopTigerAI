import { createTiger } from './tiger.js';
import { bindLiveRound } from './live-round.js';
import { bindGymFloor } from './gym-floor.js?v=challenge-resend';
import { loadGymReviews, loadPushSettings, refreshReviewHistory, restoreReview } from './station.js';

const onboarding = ['welcome', 'about', 'measurements', 'goals', 'experience', 'fighter', 'identity'];
const labels = ['About you', 'Weight and height', 'Boxing goals', 'Experience', 'Choose your tiger', 'Fighter card'];
const otherScreens = { signup: 'New member sign-up', login: 'Member access', gym: 'Your corner', round: 'Training', training: 'Video review', calibrate: 'Fuel', 'in-person': 'Gym check-in', store: 'Top Tiger Team Boxing' };
const mainTabs = [...document.querySelectorAll('#gym-nav button')];
const gymNav = document.querySelector('#gym-nav');
const stage = document.querySelector('#tiger-stage');
const canvas = document.querySelector('#tiger');
const status = document.querySelector('#tiger-status');
const ringName = document.querySelector('#ring-name');
const card = document.querySelector('#fighter-card');
const signup = document.querySelector('#signup-form');
const signupEmail = document.querySelector('#signup-email');
const signupEmailConfirm = document.querySelector('#signup-email-confirm');
const signupPassword = document.querySelector('#signup-password');
const signupPasswordConfirm = document.querySelector('#signup-password-confirm');
const goalsForm = document.querySelector('#goals-form');
const goalsError = document.querySelector('#goals-error');
const experienceForm = document.querySelector('#experience-form');
const goalFocus = {
  basics: 'Stance and footwork',
  technique: 'Form review and targeted drills',
  fitness: 'Build consistency with timed rounds',
  weight: 'Build a regular training routine',
  confidence: 'Build a repeatable gym routine',
  competition: 'Discuss competition readiness with a coach',
};
const programNames = {
  beginner: 'Bengal Tiger · First Bell',
  rookie: 'Sumatran Tiger · Boxing Foundations',
  developing: 'Indochinese Tiger · Skill Builder',
  skilled: 'Amur Tiger · Performance Review',
};
const programDescriptions = {
  beginner: 'Get comfortable with the basics of boxing at your own pace.',
  rookie: 'Build confidence in stance, footwork, and the jab.',
  developing: 'Make familiar boxing skills more consistent from round to round.',
  skilled: 'Use round reviews to find one specific improvement at a time.',
};
const finishes = {
  amber: [1, 0.54, 0.18],
  ivory: [0.86, 0.86, 0.77],
  copper: [0.83, 0.39, 0.27],
};

let current = 'welcome';
let finish = document.querySelector('input[name="finish"]:checked').value;
let tigerType = '';
let tiger;
let loading;
let rounds = 0;
const dailyRounds = new Map();
const roundsPerLevel = 3;
const xpPerRound = 25;
let pendingRound;
let roundQuest;
let roundLength = 120000;
let remaining = roundLength;
let deadline;
let clockInterval;
const clock = document.querySelector('#round-clock');
const roundStatus = document.querySelector('#round-status');
const roundToggle = document.querySelector('#round-toggle');
const liveRound = bindLiveRound(() => Boolean(deadline && Date.now() < deadline));

function showScreen(id) {
  if (current === 'signup' && id !== 'signup') {
    signup.reset();
    signupEmailConfirm.setCustomValidity('');
    signupPasswordConfirm.setCustomValidity('');
  }
  if (current === 'login' && id !== 'login') document.querySelector('#login-form').reset();
  if (current === 'round' && id !== 'round') {
    if (deadline) pauseRound();
    liveRound.stop();
  }
  current = id;
  if (id === 'about' || id === 'gym') {
    const destination = document.getElementById(id);
    const deletion = document.querySelector('#delete-account-panel');
    if (deletion.parentElement !== destination) {
      deletion.open = false;
      deletion.querySelector('form').reset();
      destination.append(deletion);
    }
  }
  const stepNumber = onboarding.indexOf(id);
  for (const screen of [...onboarding, ...Object.keys(otherScreens)]) {
    document.getElementById(screen).hidden = screen !== id;
  }
  document.querySelector('#boxing-header').hidden = id === 'welcome';
  document.querySelector('#back').disabled = id === 'about' && !savedProfile;
  document.querySelector('#step-label').textContent = stepNumber > 0
    ? stepNumber + ' of ' + labels.length + ' · ' + labels[stepNumber - 1]
    : otherScreens[id] ?? '';
  document.querySelector('.steps').hidden = stepNumber < 1;
  document.querySelectorAll('.steps i').forEach((step, index) => {
    step.classList.toggle('active', index < stepNumber);
  });
  const tabIndex = mainTabs.findIndex(tab => tab.dataset.next === (id === 'round' ? 'gym' : id));
  gymNav.hidden = tabIndex < 0 || id === 'round';
  if (tabIndex >= 0) gymNav.style.setProperty('--active-tab', tabIndex);
  document.querySelector('.station').classList.toggle('with-nav', !gymNav.hidden);
  for (const [index, tab] of mainTabs.entries()) {
    if (index === tabIndex) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  }

  const slot = document.querySelector('#' + id + ' .stage-slot');
  stage.hidden = !slot;
  if (slot) {
    slot.append(stage);
    loading ??= createTiger(canvas).then(model => {
      tiger = model;
      canvas.hidden = false;
      status.hidden = true;
      paintTiger();
    }).catch(() => {
      status.textContent = 'The 3D preview is unavailable.';
    });
    paintTiger();
  }

  const name = ringName.value.trim();
  card.textContent = name ? name + ' · Boxing' : 'Boxing';
  if (id === 'gym') {
    updateGym(name);
    updateStartingPlan();
  }
  if (id === 'calibrate') updateFuel();
  if (id === 'training') {
    refreshReviewHistory();
    loadPushSettings();
  }
  if (id === 'in-person') {
    gymFloor.open(isCoach);
    loadGymReviews(isCoach);
  } else gymFloor.close();
  window.scrollTo(0, 0);
  document.getElementById(id + '-title').focus({ preventScroll: true });
}

function updateStartingPlan() {
  const experience = new FormData(experienceForm).get('experience');
  const months = Number(document.querySelector('#training-months').value);
  const goals = new FormData(goalsForm).getAll('goal');
  const weightGoal = goals.includes('weight');
  const boxingTrack = programNames[experience];
  document.querySelector('#plan-title').textContent = weightGoal ? 'Malayan Tiger · Boxing Conditioning' : boxingTrack;
  document.querySelector('#plan-description').textContent = weightGoal
    ? 'Build a consistent boxing and conditioning routine at your current level.'
    : programDescriptions[experience];
  const firstStep = months === 0
    ? 'Start with a short introductory round.'
    : months < 6
      ? 'Start by repeating one familiar drill across a few sessions.'
      : 'Start by reviewing a recent round and choosing one thing to improve.';
  document.querySelector('#plan-start').hidden = weightGoal;
  document.querySelector('#plan-start').textContent = firstStep;
  const companionTrack = document.querySelector('#plan-boxing-track');
  companionTrack.hidden = !weightGoal;
  companionTrack.textContent = weightGoal ? 'Boxing skills track · ' + boxingTrack + '. ' + firstStep : '';
  const focus = document.querySelector('#plan-focus');
  focus.replaceChildren();
  for (const goal of goals) {
    const item = document.createElement('li');
    item.textContent = goalFocus[goal];
    focus.append(item);
  }
}

function boxingLevel() {
  return Math.floor(rounds / roundsPerLevel) + 1;
}

function dayKey(date = new Date()) {
  return date.toDateString();
}

function levelDrill(date) {
  const level = boxingLevel();
  const drills = level === 1 ? [
    ['Jab and reset', 'Throw one slow jab, then bring your hand back to guard.'],
    ['Stance and step', 'Take one small step forward and back without crossing your feet.'],
  ] : level <= 3 ? [
    ['One-two and reset', 'Throw a jab–cross, then return both hands to guard.'],
    ['Double jab', 'Throw two light jabs, then reset your stance.'],
  ] : [
    ['One-two and pivot', 'Throw a jab–cross, then pivot and reset your stance.'],
    ['Change the rhythm', 'Alternate a slow jab–cross with a quick one.'],
  ];
  const [title, prompt] = drills[date.getDay() % drills.length];
  return { title, prompt, seconds: level === 1 ? 30 : level <= 3 ? 45 : 60 };
}

function dailyQuest(date) {
  const done = dailyRounds.get(dayKey(date)) ?? new Set();
  const midnight = new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1);
  const minutesLeft = Math.ceil((midnight - date) / 60000);
  const hours = Math.floor(minutesLeft / 60);
  const minutes = minutesLeft % 60;
  return {
    done,
    drill: levelDrill(date),
    timeLeft: [hours && hours + 'h', minutes && minutes + 'm'].filter(Boolean).join(' '),
  };
}

function renderQuest(date = new Date()) {
  const { done, drill, timeLeft } = dailyQuest(date);
  const complete = done.size === 2;
  const status = document.querySelector('#gym-today');
  status.textContent = complete ? 'Complete' : done.size + ' of 2 complete';
  status.toggleAttribute('data-complete', complete);
  document.querySelector('#quest-level-title').textContent = drill.title;
  for (const [kind, duration] of [['shadowboxing', '2 min'], ['level', drill.seconds + ' sec']]) {
    document.querySelector('#quest-' + kind + '-detail').textContent =
      done.has(kind) ? 'Complete · Practice again' : duration + ' · +25 XP';
  }
  const countdown = document.querySelector('#quest-countdown');
  countdown.hidden = !complete;
  countdown.textContent = complete ? 'Next quest in ' + timeLeft : '';
}

let displayedQuestDay;
setInterval(() => {
  if (current !== 'gym') return;
  const now = new Date();
  renderQuest(now);
  if (displayedQuestDay !== dayKey(now)) {
    renderWeek(document.querySelector('#gym-week'), now);
  }
}, 15000);

function renderWeek(container, today = new Date()) {
  displayedQuestDay = dayKey(today);
  const monday = new Date(today);
  monday.setDate(today.getDate() - (today.getDay() + 6) % 7);
  container.replaceChildren();
  for (let day = 0; day < 7; day += 1) {
    const date = new Date(monday);
    date.setDate(monday.getDate() + day);
    const cell = document.createElement('span');
    cell.textContent = date.toLocaleDateString('en-US', { weekday: 'narrow' });
    const number = document.createElement('strong');
    number.textContent = date.getDate();
    cell.append(number);
    if (dayKey(date) === dayKey(today)) cell.setAttribute('aria-current', 'date');
    if (dailyRounds.has(dayKey(date))) {
      cell.dataset.trained = '';
      cell.setAttribute('aria-label', date.toLocaleDateString() + ', training complete');
    }
    container.append(cell);
  }
}

function updateGym(name) {
  const level = boxingLevel();
  const completed = rounds % roundsPerLevel;
  document.querySelector('#gym-title').textContent = name ? 'Welcome back, ' + name + '!' : 'Welcome back!';
  document.querySelector('#gym-level').textContent = 'Level ' + level + (level === 1 ? ' · Rookie' : '');
  document.querySelector('#gym-total-xp').textContent = rounds * xpPerRound + ' XP';
  document.querySelector('#gym-progress-label').textContent = (roundsPerLevel - completed) * xpPerRound + ' XP to level ' + (level + 1);
  document.querySelector('#gym-progress').value = completed * xpPerRound;
  renderQuest();
  renderWeek(document.querySelector('#gym-week'));
  renderClassOptions();
}

const classForm = document.querySelector('#class-form');
const classOptions = document.querySelector('#class-options');
const classSelection = document.querySelector('#class-selection');
const classConfirmation = document.querySelector('#class-confirmation');
const classHours = [[17], [7, 18, 19], [18, 19], [7, 18, 19], [18, 19], [7, 18, 19], [17]];
const gymClock = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', year: 'numeric', month: 'numeric', day: 'numeric',
  hour: 'numeric', minute: 'numeric', hourCycle: 'h23',
});
const classDate = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric',
  hour: 'numeric', minute: '2-digit',
});
let plannedClass;
let classConfirmationTimer;

function renderClassOptions() {
  const now = Object.fromEntries(gymClock.formatToParts().map(part => [part.type, Number(part.value)]));
  const gymNow = Date.UTC(now.year, now.month - 1, now.day, now.hour, now.minute);
  const firstDay = Date.UTC(now.year, now.month - 1, now.day);
  const checked = classOptions.querySelector('input:checked')?.value;
  classOptions.replaceChildren();
  let shown = 0;
  for (let offset = 0; shown < 3; offset += 1) {
    const day = firstDay + offset * 86400000;
    for (const hour of classHours[new Date(day).getUTCDay()]) {
      const slot = day + hour * 3600000;
      if (slot <= gymNow) continue;
      const label = document.createElement('label');
      const radio = document.createElement('input');
      radio.type = 'radio';
      radio.name = 'class-slot';
      radio.value = String(slot);
      radio.required = true;
      radio.checked = checked ? checked === radio.value : plannedClass === slot;
      label.append(radio, classDate.format(slot));
      classOptions.append(label);
      shown += 1;
      if (shown === 3) break;
    }
  }
  if (plannedClass <= gymNow) plannedClass = undefined;
  classSelection.hidden = !plannedClass;
  classSelection.textContent = plannedClass ? classDate.format(plannedClass) + ' ET' : '';
}

classForm.addEventListener('submit', event => {
  event.preventDefault();
  plannedClass = Number(new FormData(classForm).get('class-slot'));
  renderClassOptions();
  if (!plannedClass) return;
  const picker = classForm.closest('details');
  picker.open = false;
  picker.querySelector('summary').focus({ preventScroll: true });
  clearTimeout(classConfirmationTimer);
  classConfirmation.textContent = 'See you in the gym, Tiger!';
  classConfirmationTimer = setTimeout(() => { classConfirmation.textContent = ''; }, 4000);
});

function updateClock() {
  if (deadline) remaining = Math.max(0, deadline - Date.now());
  const seconds = Math.ceil(remaining / 1000);
  clock.textContent = Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
  if (remaining === 0 && deadline) {
    clearInterval(clockInterval);
    deadline = undefined;
    pendingRound = crypto.randomUUID();
    saveRoundProgress();
    liveRound.stop('Round complete.');
  }
}

function pauseRound() {
  updateClock();
  if (!deadline) return;
  clearInterval(clockInterval);
  deadline = undefined;
  liveRound.resetMotion();
  roundStatus.textContent = 'Round paused.';
  roundToggle.textContent = 'Resume round';
}

roundToggle.addEventListener('click', () => {
  if (pendingRound) {
    saveRoundProgress();
    return;
  }
  if (deadline) {
    pauseRound();
    return;
  }
  if (remaining === 0) remaining = roundLength;
  if (remaining === roundLength) liveRound.reset();
  deadline = Date.now() + remaining;
  roundStatus.textContent = '';
  roundToggle.textContent = 'Pause round';
  updateClock();
  clockInterval = setInterval(updateClock, 200);
});

const meals = [];
let weighIn;
const weighForm = document.querySelector('#weigh-form');
const mealForm = document.querySelector('#meal-form');

function updateFuel() {
  renderWeek(document.querySelector('#fuel-week'));
  const weight = document.querySelector('#weight');
  const currentWeight = weighIn ?? (weight.value ? weight.value + ' ' + weight.nextElementSibling.value : '');
  document.querySelector('#weigh-summary').textContent = currentWeight ? 'Weight · ' + currentWeight + ' · Weigh in' : 'Weigh in';
  const todaysMeals = meals.filter(meal => meal.date === dayKey());
  for (const nutrient of ['kcal', 'protein', 'carbs', 'fat']) {
    const total = todaysMeals.reduce((sum, meal) => sum + meal[nutrient], 0);
    document.querySelector('#fuel-' + nutrient).textContent = total.toLocaleString() + (nutrient === 'kcal' ? '' : ' g');
  }
  const list = document.querySelector('#meal-list');
  list.replaceChildren();
  for (const meal of todaysMeals) {
    const row = document.createElement('li');
    row.textContent = meal.name + ' · ' + meal.kcal + ' kcal';
    list.append(row);
  }
  list.hidden = !todaysMeals.length;
  document.querySelector('#meal-empty').hidden = Boolean(todaysMeals.length);
  document.querySelector('#meal-count').textContent = todaysMeals.length + ' today';
}

weighForm.addEventListener('submit', event => {
  event.preventDefault();
  weighIn = document.querySelector('#weigh-value').value + ' ' + document.querySelector('#weigh-unit').value;
  weighForm.closest('details').open = false;
  updateFuel();
});

mealForm.addEventListener('submit', event => {
  event.preventDefault();
  const data = new FormData(mealForm);
  const name = data.get('meal').trim();
  if (!name) return;
  meals.push({
    name, date: dayKey(), kcal: Number(data.get('kcal')),
    protein: Number(data.get('protein')), carbs: Number(data.get('carbs')), fat: Number(data.get('fat')),
  });
  mealForm.reset();
  mealForm.closest('details').open = false;
  updateFuel();
});

const gymFloor = bindGymFloor(accountRequest, boxingLevel);

function paintTiger() {
  if (!tiger || stage.hidden) return;
  canvas.setAttribute('aria-label', [finish, tigerType, '3D tiger model'].filter(Boolean).join(' '));
  tiger.draw(finishes[finish], tigerType === 'female' ? 0.86 : 1);
}

document.querySelectorAll('[data-next]').forEach(button => {
  button.addEventListener('click', () => {
    const quest = button.dataset.quest;
    if (quest && !pendingRound && (quest !== roundQuest || remaining === 0 || remaining === roundLength)) {
      const drill = quest === 'level' ? levelDrill(new Date()) : {
        title: 'Shadowboxing round', prompt: 'Move and throw light combinations at your own pace.', seconds: 120,
      };
      roundQuest = quest;
      roundLength = drill.seconds * 1000;
      remaining = roundLength;
      document.querySelector('#round-title').textContent = drill.title;
      document.querySelector('#round-quest-prompt').textContent = drill.prompt;
      document.querySelector('#round-reward').textContent = drill.seconds + ' seconds · +25 XP';
      roundStatus.textContent = '';
      roundToggle.textContent = 'Start round';
      updateClock();
    }
    if (button.dataset.next !== current) showScreen(button.dataset.next);
  });
});
document.querySelector('#back').addEventListener('click', () => {
  const previous = { about: 'gym', round: 'gym', training: 'gym', calibrate: 'gym', 'in-person': 'gym', store: 'gym', gym: 'identity', signup: 'welcome', login: 'welcome' };
  if (current === 'about' && !savedProfile) return;
  showScreen(previous[current] ?? onboarding[onboarding.indexOf(current) - 1]);
});

let savedProfile;
let isCoach = false;
const loginForm = document.querySelector('#login-form');
const ringForm = document.querySelector('#ring-form');
const backButton = document.querySelector('#back');

async function accountRequest(path, method = 'GET', data) {
  const response = await fetch('/api/auth/' + path, {
    method, cache: 'no-store',
    headers: { 'X-TopTiger-Request': '1', ...(data ? { 'Content-Type': 'application/json' } : {}) },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (response.status === 204) return;
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw Object.assign(new Error(result.detail || 'The account service is unavailable. Try again.'), { status: response.status });
  }
  return result;
}

async function submitAccountForm(form, action) {
  const button = form.querySelector('button[type=submit]');
  const message = form.querySelector('.form-status');
  if (button.disabled) return;
  button.disabled = true;
  backButton.disabled = true;
  message.textContent = '';
  try {
    await action();
  } catch (error) {
    message.textContent = error.status ? error.message : 'Couldn’t reach the account service. Try again.';
  } finally {
    button.disabled = false;
    backButton.disabled = current === 'about' && !savedProfile;
  }
}

function enterAccount(member) {
  accountRequest('gym/progress').then(applyProgress).catch(() => {});
  savedProfile = member.profile;
  isCoach = member.coach === true;
  document.querySelector('#coach-tools').hidden = !isCoach;
  if (!savedProfile) {
    showScreen('about');
    backButton.disabled = true;
    return;
  }
  const profile = savedProfile;
  ringName.value = profile.ring_name;
  tigerType = profile.tiger_type;
  finish = profile.finish;
  document.querySelector('#tiger-type').textContent = tigerType ? tigerType + ' tiger · Boxing' : 'Boxing';
  document.querySelector('input[name="sex"][value="' + (tigerType || 'undisclosed') + '"]').checked = true;
  document.querySelector('input[name="finish"][value="' + finish + '"]').checked = true;
  document.querySelector('input[name="experience"][value="' + profile.experience + '"]').checked = true;
  document.querySelector('#training-months').value = profile.training_months;
  for (const input of goalsForm.querySelectorAll('input[name="goal"]')) {
    input.checked = profile.goals.includes(input.value);
  }
  showScreen(new URLSearchParams(location.search).get('tab') === 'review' ? 'training' : 'gym');
  restoreReview();
}

function applyProgress(progress) {
  if (progress.rounds < rounds) return;
  rounds = progress.rounds;
  dailyRounds.clear();
  for (const entry of progress.recent) {
    const day = dayKey(new Date(entry.completed_at * 1000));
    if (!dailyRounds.has(day)) dailyRounds.set(day, new Set());
    dailyRounds.get(day).add(entry.quest);
  }
  if (current === 'gym') updateGym(ringName.value.trim());
}

async function saveRoundProgress() {
  roundToggle.disabled = true;
  roundStatus.textContent = 'Saving your XP…';
  const previousLevel = boxingLevel();
  try {
    applyProgress(await accountRequest('gym/progress/rounds/' + pendingRound + '?quest=' + roundQuest, 'PUT'));
    pendingRound = undefined;
    roundStatus.textContent = '+25 XP · ' + (boxingLevel() > previousLevel ? 'Level up!' : 'Round complete');
    roundToggle.textContent = 'Start another round';
  } catch {
    roundStatus.textContent = 'Your round is complete. Retry to save your XP.';
    roundToggle.textContent = 'Retry saving XP';
  } finally {
    roundToggle.disabled = false;
  }
}

signup.addEventListener('input', () => {
  signupEmailConfirm.setCustomValidity('');
  signupPasswordConfirm.setCustomValidity('');
});
signup.addEventListener('submit', event => {
  event.preventDefault();
  signupEmailConfirm.setCustomValidity(signupEmail.value.toLowerCase() === signupEmailConfirm.value.toLowerCase() ? '' : 'Email addresses must match.');
  signupPasswordConfirm.setCustomValidity(signupPassword.value === signupPasswordConfirm.value ? '' : 'Passwords must match.');
  if (!signup.reportValidity()) return;
  submitAccountForm(signup, async () => {
    enterAccount(await accountRequest('signup', 'POST', {
      email: signupEmail.value, password: signupPassword.value,
      first_name: document.querySelector('#signup-first').value,
      last_name: document.querySelector('#signup-last').value,
    }));
  });
});
loginForm.addEventListener('submit', event => {
  event.preventDefault();
  submitAccountForm(loginForm, async () => {
    enterAccount(await accountRequest('login', 'POST', {
      email: document.querySelector('#login-email').value,
      password: document.querySelector('#login-password').value,
    }));
  });
});
document.querySelector('#about-form').addEventListener('submit', event => {
  event.preventDefault();
  const sex = document.querySelector('input[name="sex"]:checked').value;
  tigerType = sex === 'undisclosed' ? '' : sex;
  document.querySelector('#tiger-type').textContent = tigerType ? tigerType + ' tiger · Boxing' : 'Boxing';
  showScreen('measurements');
  backButton.disabled = false;
});
document.querySelector('#measurements-form').addEventListener('submit', event => {
  event.preventDefault();
  showScreen('goals');
});
goalsForm.addEventListener('change', () => { goalsError.hidden = true; });
goalsForm.addEventListener('submit', event => {
  event.preventDefault();
  if (!goalsForm.querySelector('input:checked')) {
    goalsError.hidden = false;
    goalsForm.querySelector('input').focus();
    return;
  }
  showScreen('experience');
});
experienceForm.addEventListener('submit', event => {
  event.preventDefault();
  showScreen('fighter');
});
ringForm.addEventListener('submit', event => {
  event.preventDefault();
  submitAccountForm(ringForm, async () => {
    savedProfile = await accountRequest('profile', 'PUT', {
      ring_name: ringName.value.trim(), tiger_type: tigerType, finish,
      goals: new FormData(goalsForm).getAll('goal'),
      experience: new FormData(experienceForm).get('experience'),
      training_months: Number(document.querySelector('#training-months').value),
    });
    showScreen('gym');
    restoreReview();
  });
});
document.querySelectorAll('[data-logout]').forEach(button => {
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await accountRequest('logout', 'POST');
      location.reload();
    } catch (error) {
      button.nextElementSibling.textContent = error.message;
      button.disabled = false;
    }
  });
});
const deleteAccountForm = document.querySelector('#delete-account-form');
deleteAccountForm.addEventListener('submit', event => {
  event.preventDefault();
  submitAccountForm(deleteAccountForm, async () => {
    await accountRequest('delete-account', 'POST', { password: document.querySelector('#delete-account-password').value });
    location.reload();
  });
});
document.querySelector('.finishes').addEventListener('change', event => {
  finish = event.target.value;
  paintTiger();
});
new ResizeObserver(paintTiger).observe(canvas);
accountRequest('me').then(member => {
  if (current === 'welcome') enterAccount(member);
}).catch(() => {});
