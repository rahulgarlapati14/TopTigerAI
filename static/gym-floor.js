const tigerPixels = [
  '..##........##..',
  '.#oO#......#Oo#.',
  '.#Ooo######ooO#.',
  '..#orooooooro#..',
  '..#oorororoo#...',
  '..#ow#oooo#wo#..',
  '..#oooo##oooo#..',
  '...#owwwwwwo#...',
  '....#ww##ww#....',
  '....##rrrr##....',
  '...#ooorrooo#...',
  '..#o##oooo##o#..',
  '..####oooo####..',
  '.....#o##o#.....',
  '....#oo##oo#....',
  '....#######.....',
];
const spriteFinishes = {
  amber: ['#f68d26', '#ffbb72', '#a64d17'],
  ivory: ['#c9c9c5', '#f2f0e7', '#73736e'],
  copper: ['#bf6c42', '#ed9e66', '#743523'],
};

export function drawTiger(finish) {
  const sprite = document.createElement('canvas');
  sprite.className = 'gym-tiger';
  sprite.width = sprite.height = 16;
  sprite.setAttribute('aria-hidden', 'true');
  const ctx = sprite.getContext('2d');
  if (!ctx) return sprite;
  const [body, light, shade] = spriteFinishes[finish] ?? spriteFinishes.amber;
  const palette = { '#': '#101010', o: body, O: light, r: shade, w: '#fff1da' };
  tigerPixels.forEach((line, y) => Array.from(line).forEach((pixel, x) => {
    if (!palette[pixel]) return;
    ctx.fillStyle = palette[pixel];
    ctx.fillRect(x, y, 1, 1);
  }));
  return sprite;
}

export function bindGymFloor(request, level) {
  const find = id => document.getElementById(id);
  const roster = find('gym-roster');
  const profile = find('gym-tiger-profile');
  const checkIn = find('check-in');
  const status = find('check-in-status');
  const dashboard = find('gym-coach-dashboard');
  const more = find('gym-more-registrations');
  let timer, active, refreshing, changing, selected, visit, snapshot, page;
  let revision = 0;
  let presenceRevision = 0;
  let coachAccess = false;
  let inviteSnapshot;
  const inviteLoadError = 'Couldn’t load sparring invitations.';

  function label(tiger) {
    return tiger.name + (tiger.you ? ' (you)' : '');
  }

  async function showProfile(tiger) {
    profile.replaceChildren();
    profile.hidden = !tiger;
    if (!tiger) return;
    const name = document.createElement('h4');
    const details = document.createElement('p');
    name.textContent = label(tiger);
    details.textContent = 'Level ' + tiger.level + (tiger.experience ? ' · ' + tiger.experience : '');
    profile.append(name, details);
    const stats = document.createElement('p');
    stats.textContent = 'Loading record…';
    profile.append(stats);
    const route = 'gym/tigers/' + tiger.id;
    const result = document.createElement('p');
    result.className = 'form-status';
    result.setAttribute('role', 'status');
    if (!tiger.you && visit) {
      const invite = document.createElement('button');
      invite.className = 'primary gym-profile-action';
      invite.type = 'button';
      invite.textContent = 'Challenge';
      invite.addEventListener('click', async () => {
        invite.disabled = true;
        try {
          await request(route + '/invite', 'POST');
          result.textContent = 'Invitation sent. A coach needs to supervise any sparring.';
          refreshInvites();
        } catch (error) {
          result.textContent = error.message;
          invite.disabled = false;
        }
      });
      profile.append(invite);
    }
    if (coachAccess) {
      const form = document.createElement('form');
      const outcome = document.createElement('select');
      outcome.setAttribute('aria-label', 'Recorded bout outcome');
      for (const [value, title] of [['win', 'Win'], ['loss', 'Loss'], ['draw', 'Draw']]) {
        outcome.add(new Option(title, value));
      }
      const save = document.createElement('button');
      save.className = 'secondary';
      save.textContent = 'Log bout result';
      form.className = 'gym-profile-action';
      form.append(outcome, save);
      form.addEventListener('submit', async event => {
        event.preventDefault();
        save.disabled = true;
        try {
          await request(route + '/bouts', 'POST', { outcome: outcome.value });
          if (selected === tiger.id) showProfile(tiger);
        } catch (error) {
          result.textContent = error.message;
          save.disabled = false;
        }
      });
      profile.append(form);
    }
    profile.append(result);
    try {
      const data = await request(route);
      if (!stats.isConnected) return;
      const record = data.record;
      const bouts = data.bouts
        ? data.bouts + (data.bouts === 1 ? ' bout' : ' bouts') + ' · ' + record.win + 'W–' + record.loss + 'L–' + record.draw + 'D'
        : 'No bouts recorded';
      stats.textContent = bouts;
    } catch {
      stats.textContent = 'Record unavailable.';
    }
  }

  async function refreshInvites() {
    if (!active) return;
    const container = find('gym-invites');
    const message = find('gym-invite-status');
    try {
      const invites = await request('gym/invites');
      if (!active) return;
      if (message.textContent === inviteLoadError) message.textContent = '';
      const next = JSON.stringify(invites);
      if (next === inviteSnapshot) return;
      container.replaceChildren();
      if (!invites.length) {
        const empty = document.createElement('li');
        empty.textContent = 'No invitations this visit.';
        container.append(empty);
      }
      for (const invite of invites) {
        const row = document.createElement('li');
        const state = new Map([
          ['pending', 'Pending'], ['accepted', invite.incoming ? 'Accepted' : 'Approved'],
          ['declined', 'Denied'], ['cancelled', 'Cancelled'],
        ]);
        const description = document.createElement('span');
        description.textContent = (invite.incoming ? 'From ' : 'To ') + invite.name + ' · ' + (state.get(invite.status) ?? 'Status unavailable');
        row.append(description);
        row.className = 'gym-invite-row';
        const replies = invite.incoming && invite.status === 'pending'
          ? [['accepted', 'Accept'], ['declined', 'Deny']]
          : ['pending', 'accepted'].includes(invite.status) ? [['cancelled', 'Cancel challenge']] : [];
        if (replies.length) {
          const actions = document.createElement('div');
          actions.className = 'gym-invite-actions';
          for (const [reply, caption] of replies) {
            const button = document.createElement('button');
            button.className = 'secondary';
            button.type = 'button';
            button.textContent = caption;
            button.addEventListener('click', async () => {
              for (const control of actions.children) control.disabled = true;
              try {
                await request('gym/invites/' + invite.id, 'PUT', { status: reply });
                message.textContent = {
                  accepted: 'Accepted. Ask a coach to supervise.',
                  declined: 'Challenge denied.',
                  cancelled: 'Challenge cancelled.',
                }[reply];
                refreshInvites();
              } catch (error) {
                message.textContent = error.message;
                for (const control of actions.children) control.disabled = false;
              }
            });
            actions.append(button);
          }
          row.append(actions);
        }
        container.append(row);
      }
      inviteSnapshot = next;
    } catch {
      if (active) message.textContent = inviteLoadError;
    }
  }

  function render(tigers) {
    visit = tigers.find(tiger => tiger.you);
    checkIn.firstChild.textContent = visit ? 'Check out ' : 'Check in ';
    find('gym-live-count').textContent = tigers.length + ' here';
    const presentCount = find('gym-present-count');
    if (presentCount) presentCount.textContent = tigers.length;
    find('roster-empty').hidden = Boolean(tigers.length);
    find('gym-map-help').hidden = !tigers.length;
    find('roster-empty').textContent = 'The floor is empty. Check in to put your tiger on the map.';
    const next = JSON.stringify(tigers);
    if (next === snapshot) return;
    snapshot = next;
    const focused = document.activeElement?.dataset.tiger;
    roster.replaceChildren();
    showProfile(tigers.find(tiger => tiger.id === selected));
    for (const tiger of tigers) {
      const spot = document.createElement('li');
      const button = document.createElement('button');
      const name = document.createElement('strong');
      const rank = document.createElement('small');
      button.type = 'button';
      button.dataset.tiger = tiger.id;
      button.setAttribute('aria-pressed', String(tiger.id === selected));
      name.textContent = label(tiger);
      rank.textContent = 'Level ' + tiger.level;
      button.append(drawTiger(tiger.finish), name, rank);
      button.addEventListener('click', () => {
        selected = tiger.id;
        for (const entry of roster.querySelectorAll('button')) {
          entry.setAttribute('aria-pressed', String(entry === button));
        }
        showProfile(tiger);
      });
      spot.append(button);
      roster.append(spot);
      if (focused === tiger.id) button.focus({ preventScroll: true });
    }
  }

  async function refresh() {
    if (!active || refreshing || changing) return;
    const requested = presenceRevision;
    refreshing = true;
    try {
      const result = await request('gym/presence');
      if (active && requested === presenceRevision) {
        render(result.tigers);
        checkIn.disabled = false;
        if (visit && visit.level < level()) await request('gym/presence', 'PUT', { level: level() });
      }
    } catch {
      if (active && requested === presenceRevision) status.textContent = 'Couldn’t refresh the gym floor.';
    } finally {
      refreshing = false;
      if (requested !== presenceRevision) refresh();
    }
  }

  checkIn.addEventListener('click', async () => {
    if (checkIn.disabled) return;
    changing = true;
    presenceRevision += 1;
    checkIn.disabled = true;
    status.textContent = '';
    try {
      await request('gym/presence', visit ? 'DELETE' : 'PUT', visit ? undefined : { level: level() });
      snapshot = undefined;
      status.textContent = visit ? 'Checked out.' : 'See you on the floor, Tiger!';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      checkIn.disabled = false;
      changing = false;
      await refresh();
    }
  });

  async function registrations(nextPage) {
    const requestRevision = ++revision;
    more.disabled = true;
    const message = find('gym-registration-status');
    message.textContent = '';
    try {
      const result = await request('gym/registrations?page=' + nextPage);
      if (!active || requestRevision !== revision) return;
      const counts = find('gym-registration-counts');
      counts.replaceChildren();
      for (const [caption, value] of [['Registered', result.total], ['Setup complete', result.ready], ['Checked in now', result.present]]) {
        const item = document.createElement('div');
        const title = document.createElement('dt');
        const amount = document.createElement('dd');
        title.textContent = caption;
        amount.textContent = value;
        if (caption === 'Checked in now') amount.id = 'gym-present-count';
        item.append(title, amount);
        counts.append(item);
      }
      const list = find('gym-registrations');
      if (nextPage === 1) list.replaceChildren();
      for (const member of result.members) {
        const row = document.createElement('li');
        const name = document.createElement('strong');
        const email = document.createElement('p');
        const detail = document.createElement('small');
        name.textContent = member.name + (member.ring_name ? ' · ' + member.ring_name : '');
        email.textContent = member.email;
        detail.textContent = [
          member.registered_at && new Date(member.registered_at).toLocaleDateString(),
          member.setup_complete ? 'Setup complete' : 'Setup pending',
          member.level != null ? 'Checked in · Level ' + member.level : 'Away',
        ].filter(Boolean).join(' · ');
        row.append(name, email, detail);
        list.append(row);
      }
      page = nextPage;
      more.hidden = page * result.page_size >= result.total;
      if (!result.total) message.textContent = 'No registrations yet.';
    } catch {
      if (active && requestRevision === revision) message.textContent = 'Couldn’t load registrations.';
    } finally {
      if (requestRevision === revision) more.disabled = false;
    }
  }

  more.addEventListener('click', () => registrations(page + 1));
  return {
    open(isCoach) {
      active = true;
      coachAccess = isCoach;
      clearInterval(timer);
      refresh();
      refreshInvites();
      timer = setInterval(() => { refresh(); refreshInvites(); }, 10000);
      dashboard.hidden = !isCoach;
      if (isCoach) registrations(1);
    },
    close() {
      active = false;
      clearInterval(timer);
    },
  };
}
