import { armExtension, arms } from './live-round.js';

export function predictThrows({ keypoints, sampleHz, model: poseModel }, model) {
  const { offsetsSeconds, center, scale, intercept, weights } = model;
  if (model.schemaVersion !== 1 || poseModel !== model.poseModel || sampleHz !== 20 ||
      weights.length !== offsetsSeconds.length * 4 || center.length !== weights.length ||
      scale.length !== weights.length) throw new Error('The weights are incompatible with this pose analysis.');

  const offsets = offsetsSeconds.map(seconds => Math.round(seconds * sampleHz));
  const missing = [0, 0, 0, 0];
  const poses = keypoints.map(frame => frame?.map(([x, y, , visibility]) => ({ x, y, visibility })));
  const events = [];
  for (const [hand, joints] of Object.entries(arms)) {
    const [shoulder, , wrist] = joints;
    const motion = poses.map(pose => {
      const ratio = armExtension(pose, joints);
      if (ratio === null) return missing;
      const dx = pose[wrist].x - pose[shoulder].x;
      return [1, ratio, hand === 'left' ? dx : -dx, pose[wrist].y - pose[shoulder].y];
    });
    const candidates = [];
    for (let index = 0; index < motion.length; index += 1) {
      const frames = offsets.map(offset => motion[index + offset] ?? missing);
      if (frames.filter(frame => frame[0]).length < 3) continue;
      const logit = frames.flat().reduce((sum, value, feature) =>
        sum + (value - center[feature]) / scale[feature] * weights[feature], intercept);
      if (logit >= 0) candidates.push({ time: index / sampleHz, logit });
    }
    const chosen = [];
    candidates.sort((a, b) => b.logit - a.logit);
    for (const { time } of candidates) {
      if (chosen.every(previous => Math.abs(time - previous) >= .35)) chosen.push(time);
    }
    events.push(...chosen.map(time => ({ hand, time })));
  }
  return events.sort((a, b) => a.time - b.time);
}
