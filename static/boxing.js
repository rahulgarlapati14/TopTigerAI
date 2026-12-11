import { createTiger } from './tiger.js';
import { bindLiveRound } from './live-round.js';
import { bindGymFloor, drawTiger } from './gym-floor.js?v=profile-avatar';
import { bindStore } from './store.js?v=passes';
import { loadGymReviews, loadPushSettings, refreshReviewHistory, restoreReview } from './station.js?v=review-upload';

const onboarding = ['welcome', 'about', 'measurements', 'goals', 'experience', 'fighter', 'identity'];
const labels = ['About you', 'Weight and height', 'Boxing goals', 'Experience', 'Choose your tiger', 'Fighter card'];
const memberScreens = ['gym', 'round', 'training', 'calibrate', 'in-person', 'store', 'profile', 'giveaways'];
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
const programSessions = {
  beginner: {
    rounds: 'Do one easy two-minute round. Throw one light jab at a time. Bring your hand back to your cheek after each jab.',
    progress: 'Try adding a second round when you can finish the first while staying balanced and bringing your hands back up.',
  },
  rookie: {
    rounds: 'Do two two-minute rounds with one minute of rest. Practice the jab in round one. Add a small step after each jab in round two.',
    progress: 'Add a jab–cross when you can jab and step without crossing your feet or losing your stance.',
  },
  developing: {
    rounds: 'Do two two-minute rounds with one minute of rest. Practice the jab–cross in round one. In round two, take a small step to the side after each combination.',
    progress: 'Try changing your pace when you can step out of the combination and return to guard consistently.',
  },
  skilled: {
    rounds: 'Do three two-minute rounds with one minute of rest between rounds. Pick one focus, like returning to guard, and keep it through all three.',
    progress: 'Review a clip or ask your coach about that one skill. Choose a new focus when you can hold it through the final round.',
  },
};
const programDrills = {
  beginner: ['Find your stance and throw single light jabs.', 'Step forward and back without crossing your feet.', 'Jab once, bring your hand to guard, then reset your stance.'],
  rookie: ['Practice returning your jab to guard.', 'Take a small step after each jab.', 'Build a light jab–cross, then reset.'],
  developing: ['Practice a relaxed jab–cross.', 'Step to the side after each combination.', 'Alternate slower combinations with brief bursts.'],
  skilled: ['Pick one cue, such as returning to guard, and hold it through the round.', 'Practice changing pace without losing your stance.', 'Move to a new angle after each combination.'],
  conditioning: ['Shadowbox at a pace where you can speak comfortably.', 'Alternate easy footwork with light combinations.', 'Keep your movement steady from the start to the end of the round.'],
};
const finishes = {
  amber: [1, 0.54, 0.18],
  ivory: [0.86, 0.86, 0.77],
  copper: [0.83, 0.39, 0.27],
};

let current = 'welcome';
let analysisEnabled = false;
let accountEmailEnabled = false;
let emailVerified = false;
let profileReturn = 'gym';
let giveawayReturn = 'profile';
let finish = document.querySelector('input[name="finish"]:checked').value;
let tigerType = '';
let tiger;
let loading;
let rounds = 0;
let recentRounds;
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
  if (current === 'store' && id !== 'store') store.close();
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
  if (id === 'about' || id === 'profile') {
    const destination = document.getElementById(id === 'profile' ? 'profile-account' : id);
    const deletion = document.querySelector('#delete-account-panel');
    if (deletion.parentElement !== destination) {
      deletion.open = false;
      deletion.querySelector('form').reset();
      destination.append(deletion);
    }
  }
  const stepNumber = onboarding.indexOf(id);
  for (const screen of [...onboarding, 'signup', 'login', 'recovery', ...memberScreens]) {
    document.getElementById(screen).hidden = screen !== id;
  }
  document.querySelector('#boxing-header').hidden = id === 'welcome';
  document.querySelector('#back').disabled = id === 'about' && !savedProfile;
  document.querySelector('#open-profile').hidden = !savedProfile || !memberScreens.includes(id) || ['profile', 'giveaways'].includes(id);
  document.querySelector('#step-label').textContent = stepNumber > 0
    ? stepNumber + ' of ' + labels.length + ' · ' + labels[stepNumber - 1]
    : '';
  document.querySelector('.steps').hidden = stepNumber < 1;
  document.querySelectorAll('.steps i').forEach((step, index) => {
    step.classList.toggle('active', index < stepNumber);
  });
  const visibleTabs = mainTabs.filter(tab => !tab.hidden);
  const tabIndex = visibleTabs.findIndex(tab => tab.dataset.next === (id === 'round' ? 'gym' : id));
  gymNav.hidden = tabIndex < 0 || id === 'round';
  if (tabIndex >= 0) gymNav.style.setProperty('--active-tab', tabIndex);
  document.querySelector('.station').classList.toggle('with-nav', !gymNav.hidden);
  for (const [index, tab] of visibleTabs.entries()) {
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
    loadProgram();
  }
  if (id === 'profile') {
    document.querySelector('#profile-name').textContent = savedProfile.ring_name;
    updateProfilePhoto();
    updateProfileProgress();
  }
  if (id === 'calibrate') updateFuel();
  if (id === 'store') store.open();
  if (id === 'giveaways') loadGiveawayEntries();
  if (id === 'training' && analysisEnabled) {
    refreshReviewHistory();
    loadPushSettings();
  }
  if (id === 'in-person') {
    gymFloor.open(isCoach);
    if (analysisEnabled) loadGymReviews(isCoach);
  } else gymFloor.close();
  window.scrollTo(0, 0);
  document.getElementById(id + '-title').focus({ preventScroll: true });
}

function updateStartingPlan() {
  const selectedExperience = new FormData(experienceForm).get('experience');
  const assigned = programState?.current?.track ?? programState?.last_completed?.track;
  const experience = Object.hasOwn(programSessions, assigned) ? assigned
    : Object.hasOwn(programSessions, selectedExperience) ? selectedExperience : 'beginner';
  const months = Number(document.querySelector('#training-months').value);
  const goals = new FormData(goalsForm).getAll('goal');
  const weightGoal = assigned ? assigned === 'conditioning' : goals.includes('weight');
  const boxingTrack = programNames[experience];
  document.querySelector('#plan-title').textContent = weightGoal ? 'Malayan Tiger · Boxing Conditioning' : boxingTrack;
  document.querySelector('#plan-description').textContent = weightGoal
    ? 'Build a consistent boxing and conditioning routine at your current level.'
    : programDescriptions[experience];
  const firstStep = months === 0
    ? 'Try today’s short drill at an easy pace. Take a moment to find your stance first.'
    : months < 6
      ? 'Try today’s short drill, then use the same cue in your first full round.'
      : 'Pick one thing to improve. Use today’s short drill to work on it before your full round.';
  document.querySelector('#plan-start').textContent = firstStep;
  const companionTrack = document.querySelector('#plan-boxing-track');
  companionTrack.hidden = !weightGoal;
  companionTrack.textContent = weightGoal ? 'Boxing skills track · ' + boxingTrack : '';
  const session = programSessions[experience];
  const steps = [
    'Warm up for two minutes with light steps and relaxed shoulder movement.',
    weightGoal
      ? 'Start with one easy two-minute round. Keep a pace where you can still speak comfortably. If you feel ready, rest for a minute and repeat.'
      : session.rounds,
    'Finish with a minute of easy movement. Pick one thing you want to repeat next time.',
  ];
  const sessionList = document.querySelector('#plan-session');
  sessionList.replaceChildren(...steps.map(step => {
    const item = document.createElement('li');
    item.textContent = step;
    return item;
  }));
  document.querySelector('#plan-progress').textContent = weightGoal
    ? 'Repeat this session on your next visit. When it feels comfortable from start to finish, build toward the rounds in your boxing skills track.'
    : session.progress;
  document.querySelector('#plan-goals').hidden = goals.length === 0;
  const focus = document.querySelector('#plan-focus');
  focus.replaceChildren();
  for (const goal of goals) {
    const item = document.createElement('li');
    item.textContent = goalFocus[goal];
    focus.append(item);
  }
}

let programState;
let loadingProgram;
const programStart = document.querySelector('#program-start');
const programForm = document.querySelector('#program-session');
const programStatus = document.querySelector('#program-status');

function renderProgram() {
  const session = programState.current;
  const next = (programState.last_completed?.number ?? 0) + 1;
  programStart.hidden = Boolean(session);
  programStart.disabled = false;
  programStart.textContent = next === 1 ? 'Start my program' : 'Start session ' + next;
  programForm.hidden = !session;
  if (!session) return;
  const drills = programDrills[session.track];
  const drill = drills[(session.lesson - 1) % drills.length];
  const duration = { standard: 60, shorter: 30, challenge: 90 }[session.adjustment];
  document.querySelector('#program-session-title').textContent = 'Session ' + session.number + ' · In progress';
  document.querySelector('#program-session-drill').textContent = drill + ' Aim for ' + duration + ' seconds.';
}

function loadProgram() {
  if (programState) return;
  loadingProgram ??= accountRequest('gym/program').then(state => {
    programState = state;
    if (current === 'gym') updateStartingPlan();
    renderProgram();
  }).catch(() => {
    programStatus.textContent = 'Couldn’t load your program. Open Corner again to retry.';
  }).finally(() => { loadingProgram = undefined; });
}

async function saveProgram(path, button, data) {
  button.disabled = true;
  programStatus.textContent = 'Saving…';
  try {
    programState = await accountRequest(path, 'PUT', data);
    renderProgram();
    updateStartingPlan();
    programStatus.textContent = data ? 'Session complete. Your next session is ready.' : 'Session saved. You can resume it anytime.';
    return true;
  } catch (error) {
    programStatus.textContent = error.message;
    if (error.status === 409) {
      programState = undefined;
      loadProgram();
    }
    return false;
  } finally {
    button.disabled = false;
  }
}

programStart.addEventListener('click', () => {
  if (!programState) return;
  const next = (programState.last_completed?.number ?? 0) + 1;
  saveProgram('gym/program/sessions/' + next, programStart);
});
programForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!programState?.current) return;
  const path = 'gym/program/sessions/' + programState.current.number + '/complete';
  const difficulty = document.querySelector('#program-difficulty').value;
  if (await saveProgram(path, event.submitter, { difficulty })) programForm.reset();
});

function boxingLevel() {
  return Math.floor(rounds / roundsPerLevel) + 1;
}

function updateProfileProgress() {
  if (!recentRounds) return;
  document.querySelector('#profile-level').textContent = 'Level ' + boxingLevel();
  const monday = new Date();
  monday.setHours(0, 0, 0, 0);
  monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7);
  const trainingDays = [...dailyRounds.keys()].filter(day => new Date(day) >= monday).length;
  document.querySelector('#profile-rounds').textContent = rounds;
  document.querySelector('#profile-days').textContent = trainingDays;
  document.querySelector('#profile-first-bell').textContent = rounds >= 1 ? 'Earned' : '0 of 1';
  document.querySelector('#profile-ten-rounds').textContent = rounds >= 10 ? 'Earned' : rounds + ' of 10';
  const empty = document.querySelector('#profile-recent-empty');
  empty.hidden = recentRounds.length > 0;
  empty.textContent = 'Your completed rounds from the last 7 days will appear here.';
  const dates = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
  const more = document.querySelector('#profile-more-rounds');
  const expanded = more.getAttribute('aria-expanded') === 'true';
  more.hidden = recentRounds.length <= 5;
  more.textContent = expanded ? 'Show fewer rounds' : 'Show more rounds';
  const visibleRounds = expanded ? recentRounds : recentRounds.slice(0, 5);
  const items = visibleRounds.map(({ quest, completed_at }) => {
    const row = document.createElement('li');
    const label = document.createElement('strong');
    const detail = document.createElement('small');
    label.textContent = quest === 'level' ? 'Level drill' : 'Shadowboxing';
    detail.textContent = dates.format(completed_at * 1000) + ' · +' + xpPerRound + ' XP';
    row.append(label, detail);
    return row;
  });
  document.querySelector('#profile-recent').replaceChildren(...items);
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
const store = bindStore(accountRequest);

function paintTiger() {
  if (!tiger || stage.hidden) return;
  canvas.setAttribute('aria-label', [finish, tigerType, '3D tiger model'].filter(Boolean).join(' '));
  tiger.draw(finishes[finish], tigerType === 'female' ? 0.86 : 1);
}

document.querySelectorAll('[data-next]').forEach(button => {
  button.addEventListener('click', () => {
    if (button.dataset.next === 'giveaways') giveawayReturn = current;
    if (button.dataset.next === 'recovery') {
      document.querySelector('#recovery-request').hidden = false;
      document.querySelector('#recovery-reset').hidden = true;
      document.querySelector('#verify-email').hidden = true;
      document.querySelector('#recovery-sign-in').hidden = true;
      document.querySelector('#recovery-title').textContent = 'Reset password';
      document.querySelector('#recovery-status').textContent = '';
    }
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
  const previous = { about: 'gym', round: 'gym', training: 'gym', calibrate: 'gym', 'in-person': 'gym', store: 'gym', gym: 'identity', profile: profileReturn, giveaways: giveawayReturn, signup: 'welcome', login: 'welcome', recovery: 'login' };
  if (current === 'about' && !savedProfile) return;
  showScreen(previous[current] ?? onboarding[onboarding.indexOf(current) - 1]);
});
document.querySelector('#open-profile').addEventListener('click', () => {
  profileReturn = current;
  showScreen('profile');
});
document.querySelector('#profile-more-rounds').addEventListener('click', event => {
  const button = event.currentTarget;
  button.setAttribute('aria-expanded', String(button.getAttribute('aria-expanded') !== 'true'));
  updateProfileProgress();
});

let savedProfile;
let isCoach = false;
const loginForm = document.querySelector('#login-form');
const ringForm = document.querySelector('#ring-form');
const backButton = document.querySelector('#back');

function updateProfilePhoto() {
  const photo = savedProfile?.photo;
  const headerPhoto = document.querySelector('#header-avatar-photo');
  headerPhoto.hidden = !photo;
  if (photo) headerPhoto.src = photo;
  else headerPhoto.removeAttribute('src');
  document.querySelector('#header-avatar-fallback').hidden = Boolean(photo);
  document.querySelector('#remove-profile-photo').hidden = !photo;
  const avatar = document.querySelector('#profile-avatar');
  if (photo) {
    const image = document.createElement('img');
    image.alt = '';
    image.src = photo;
    avatar.replaceChildren(image);
  } else if (savedProfile) {
    avatar.replaceChildren(drawTiger(savedProfile.finish));
  }
}

async function prepareProfilePhoto(file) {
  if (file.size > 15 * 1024 * 1024) throw new Error('Choose a photo under 15 MB.');
  const source = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = source;
    await image.decode().catch(() => { throw new Error('Choose a JPEG or PNG selfie.'); });
    const size = Math.min(image.naturalWidth, image.naturalHeight);
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = Math.min(size, 256);
    canvas.getContext('2d').drawImage(image, (image.naturalWidth - size) / 2, (image.naturalHeight - size) / 2,
      size, size, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', 0.82);
  } finally {
    URL.revokeObjectURL(source);
  }
}

const photoForm = document.querySelector('#profile-photo-form');
const photoInput = document.querySelector('#profile-photo');
const savePhoto = photoForm.querySelector('button[type="submit"]');
const removePhoto = document.querySelector('#remove-profile-photo');
const photoStatus = document.querySelector('#profile-photo-status');
const editPhoto = document.querySelector('#edit-profile-photo');
const photoDetails = document.querySelector('#profile-photo-details');

editPhoto.addEventListener('click', () => {
  const open = photoDetails.hidden;
  photoDetails.hidden = !open;
  editPhoto.setAttribute('aria-expanded', String(open));
  editPhoto.textContent = open ? 'Done' : 'Edit photo';
});

for (const picker of document.querySelectorAll('.photo-picker')) {
  const input = picker.querySelector('input');
  for (const button of picker.querySelectorAll('[data-photo-source]')) {
    button.addEventListener('click', () => {
      if (button.dataset.photoSource === 'camera') input.setAttribute('capture', 'user');
      else input.removeAttribute('capture');
      input.click();
    });
  }
  input.addEventListener('change', () => {
    picker.querySelector('.photo-selection').textContent = input.files[0]?.name ?? '';
    if (input === photoInput) savePhoto.disabled = !input.files.length;
  });
}

async function saveProfilePhoto(file) {
  savePhoto.disabled = removePhoto.disabled = photoInput.disabled = true;
  photoStatus.textContent = '';
  try {
    const photo = file ? await prepareProfilePhoto(file) : null;
    savedProfile = await accountRequest('profile', 'PUT', { ...savedProfile, photo });
    photoForm.reset();
    photoForm.querySelector('.photo-selection').textContent = '';
    updateProfilePhoto();
    photoStatus.textContent = photo ? 'Profile photo saved.' : 'Profile photo removed.';
  } catch (error) {
    photoStatus.textContent = error.message;
  } finally {
    removePhoto.disabled = photoInput.disabled = false;
    savePhoto.disabled = !photoInput.files.length;
  }
}

photoForm.addEventListener('submit', event => {
  event.preventDefault();
  if (photoInput.files[0]) saveProfilePhoto(photoInput.files[0]);
});
removePhoto.addEventListener('click', () => saveProfilePhoto());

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

const giveawayForm = document.querySelector('#giveaway-form');
const giveawayCode = document.querySelector('#giveaway-code');
const giveawayPreview = document.querySelector('#giveaway-preview');
const giveawayConsent = document.querySelector('#giveaway-consent');
const giveawayStatus = document.querySelector('#giveaway-status');
const giveawaySubmit = giveawayForm.querySelector('button[type="submit"]');

function renderGiveawayEntries(entries) {
  const list = document.querySelector('#giveaway-entries');
  list.replaceChildren(...entries.map(entry => {
    const row = document.createElement('li');
    row.textContent = entry.title + ' · You’re entered';
    return row;
  }));
  if (!entries.length) {
    const row = document.createElement('li');
    row.textContent = 'No entries yet.';
    list.append(row);
  }
}

async function loadGiveawayEntries() {
  try {
    const result = await accountRequest('giveaways');
    renderGiveawayEntries(result.entries);
  } catch {
    giveawayStatus.textContent = 'Couldn’t load your entries. Try opening Giveaways again.';
  }
}

function resetGiveawayPreview() {
  giveawayPreview.hidden = true;
  giveawayConsent.checked = false;
  giveawayConsent.required = false;
  giveawaySubmit.textContent = 'Check event code';
}

giveawayCode.addEventListener('input', () => {
  resetGiveawayPreview();
  giveawayStatus.textContent = '';
});

giveawayForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (giveawaySubmit.disabled) return;
  const code = giveawayCode.value.trim();
  const confirming = !giveawayPreview.hidden;
  giveawaySubmit.disabled = giveawayCode.disabled = true;
  giveawayStatus.textContent = '';
  try {
    if (confirming) {
      const result = await accountRequest('giveaways/redeem', 'POST', { code, accept_rules: giveawayConsent.checked });
      giveawayForm.reset();
      resetGiveawayPreview();
      renderGiveawayEntries(result.entries);
      giveawayStatus.textContent = 'You’re entered!';
      return;
    }
    const campaign = await accountRequest('giveaways/preview', 'POST', { code });
    document.querySelector('#giveaway-name').textContent = campaign.title;
    document.querySelector('#giveaway-prize').textContent = campaign.prize;
    document.querySelector('#giveaway-deadline').textContent = 'Entries close ' +
      new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(campaign.closes_at * 1000);
    document.querySelector('#giveaway-rules').textContent = campaign.rules;
    giveawayPreview.hidden = false;
    giveawayConsent.required = true;
    giveawaySubmit.textContent = 'Enter giveaway';
    giveawayConsent.focus();
  } catch (error) {
    giveawayStatus.textContent = error.message;
  } finally {
    giveawaySubmit.disabled = giveawayCode.disabled = false;
  }
});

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
  accountRequest('gym/progress').then(applyProgress).catch(() => {
    document.querySelector('#profile-recent-empty').textContent = 'Couldn’t load training history.';
  });
  savedProfile = member.profile;
  emailVerified = member.email_verified === true;
  document.querySelector('#resend-verification').hidden = !accountEmailEnabled || emailVerified;
  updateProfilePhoto();
  isCoach = member.coach === true;
  document.querySelector('#coach-tools').hidden = !isCoach || !analysisEnabled;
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
  const tab = new URLSearchParams(location.search).get('tab');
  showScreen(tab === 'review' ? 'training' : tab === 'profile' ? 'profile' : tab === 'store' ? 'store' : 'gym');
  if (analysisEnabled) restoreReview();
}

function applyProgress(progress) {
  if (progress.rounds < rounds) return;
  rounds = progress.rounds;
  recentRounds = [...progress.recent].sort((first, second) => second.completed_at - first.completed_at);
  dailyRounds.clear();
  for (const entry of progress.recent) {
    const day = dayKey(new Date(entry.completed_at * 1000));
    if (!dailyRounds.has(day)) dailyRounds.set(day, new Set());
    dailyRounds.get(day).add(entry.quest);
  }
  if (current === 'gym') updateGym(ringName.value.trim());
  if (current === 'profile') updateProfileProgress();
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
    const file = document.querySelector('#onboarding-photo').files[0];
    let photo;
    if (file) {
      try {
        photo = await prepareProfilePhoto(file);
      } catch (error) {
        ringForm.querySelector('.form-status').textContent = error.message;
        return;
      }
    }
    savedProfile = await accountRequest('profile', 'PUT', {
      ring_name: ringName.value.trim(), tiger_type: tigerType, finish,
      goals: new FormData(goalsForm).getAll('goal'),
      experience: new FormData(experienceForm).get('experience'),
      training_months: Number(document.querySelector('#training-months').value),
      photo,
    });
    updateProfilePhoto();
    showScreen('gym');
    if (analysisEnabled) restoreReview();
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
const localInput = document.querySelector('#local-video-input');
const localPreview = document.querySelector('#local-video-preview');
const localRecord = document.querySelector('#local-record');
const localSave = document.querySelector('#local-video-save');
const localDiscard = document.querySelector('#local-video-discard');
const localStatus = document.querySelector('#local-video-status');
let localVideoUrl;

function clearLocalRecording() {
  localPreview.removeAttribute('src');
  localPreview.load();
  if (localVideoUrl) URL.revokeObjectURL(localVideoUrl);
  localVideoUrl = undefined;
  localPreview.hidden = localSave.hidden = localDiscard.hidden = true;
  localRecord.textContent = 'Record video';
}

localRecord.addEventListener('click', () => localInput.click());
localInput.addEventListener('change', () => {
  const file = localInput.files[0];
  if (!file) return;
  clearLocalRecording();
  localVideoUrl = URL.createObjectURL(file);
  localPreview.src = localVideoUrl;
  localPreview.hidden = localSave.hidden = localDiscard.hidden = false;
  localRecord.textContent = 'Retake video';
  localStatus.textContent = '';
});
localPreview.addEventListener('error', () => {
  localStatus.textContent = 'This video can’t be previewed on this device. You can save it or record another.';
});
localDiscard.addEventListener('click', () => {
  clearLocalRecording();
  localInput.value = '';
  localStatus.textContent = 'Video discarded.';
  localRecord.focus();
});
localSave.addEventListener('click', async () => {
  const file = localInput.files[0];
  if (!file || !localVideoUrl) return;
  const files = [file];
  try {
    if (navigator.canShare?.({ files })) {
      await navigator.share({ files });
      return;
    }
    const link = document.createElement('a');
    link.href = localVideoUrl;
    link.download = file.name || 'toptiger-round.mov';
    link.click();
  } catch (error) {
    if (error.name !== 'AbortError') localStatus.textContent = 'Couldn’t save this video. Try again.';
  }
});

accountRequest('release').then(config => {
  accountEmailEnabled = config.account_email === true;
  document.querySelector('#forgot-password').hidden = !accountEmailEnabled;
  document.querySelector('#resend-verification').hidden = !accountEmailEnabled || emailVerified;
  const gymTab = gymNav.querySelector('[data-next="in-person"]');
  gymTab.hidden = config.gym !== true;
  gymNav.style.setProperty('--tab-count', mainTabs.filter(tab => !tab.hidden).length);
  const activeTab = mainTabs.filter(tab => !tab.hidden).findIndex(tab => tab.getAttribute('aria-current') === 'page');
  if (activeTab >= 0) gymNav.style.setProperty('--active-tab', activeTab);
  if (config.analysis !== true) return;
  analysisEnabled = true;
  document.querySelector('#analysis-review').hidden = false;
  document.querySelector('#local-recording').hidden = true;
  document.querySelector('#training-title').textContent = 'Analyze';
  document.querySelectorAll('[data-analysis-only]').forEach(node => { node.hidden = false; });
  document.querySelector('#coach-tools').hidden = !isCoach;
  if (savedProfile) restoreReview();
  if (current === 'training') {
    refreshReviewHistory();
    loadPushSettings();
  }
  if (current === 'in-person') loadGymReviews(isCoach);
}).catch(() => {});
const mailLink = new URLSearchParams(location.hash.slice(1));
const recoveryStatus = document.querySelector('#recovery-status');
for (const [id, action, success] of [
  ['recovery-request', 'password/request', 'If that email has a TopTigerAI account, a reset link will arrive shortly.'],
  ['recovery-reset', 'password/reset', 'Password updated. Sign in with your new password.'],
  ['verify-email', 'email/verify', 'Email verified.'],
]) {
  const form = document.querySelector('#' + id);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter;
    button.disabled = true;
    recoveryStatus.textContent = '';
    const body = Object.fromEntries(new FormData(form));
    if (id === 'recovery-reset') body.token = mailLink.get('reset');
    if (id === 'verify-email') body.token = mailLink.get('verify');
    try {
      await accountRequest(action, 'POST', body);
      form.reset();
      recoveryStatus.textContent = success;
      if (id !== 'recovery-request') {
        form.hidden = true;
        document.querySelector('#recovery-sign-in').hidden = false;
      }
    } catch (error) {
      recoveryStatus.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}
document.querySelector('#resend-verification').addEventListener('click', async event => {
  const button = event.currentTarget;
  const status = document.querySelector('#verification-status');
  button.disabled = true;
  try {
    await accountRequest('email/resend', 'POST');
    status.textContent = 'Check your inbox for a verification link.';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
if (mailLink.has('reset') || mailLink.has('verify')) {
  history.replaceState(null, '', location.pathname + location.search);
  document.querySelector('#recovery-request').hidden = true;
  const resetting = mailLink.has('reset');
  document.querySelector(resetting ? '#recovery-reset' : '#verify-email').hidden = false;
  document.querySelector('#recovery-title').textContent = resetting ? 'Reset password' : 'Verify email';
  showScreen('recovery');
}
accountRequest('me').then(member => {
  if (current === 'welcome') enterAccount(member);
}).catch(() => {});
