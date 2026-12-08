"""Train a local prototype throw detector from browser review exports."""

import argparse
import json
from pathlib import Path

import numpy as np

from app.pose_analysis import ARM
from scripts.calibrate_throw_counter import prepare, score


OFFSETS = (-.25, -.15, -.05, 0., .05, .15, .25)


def examples(review):
    samples, marks = prepare(review)
    hz = review['sampleHz']
    for hand, (shoulder, _, wrist) in ARM.items():
        motion = np.zeros((len(samples[hand]), 4))
        for index, (_, ratio) in enumerate(samples[hand]):
            if ratio is not None:
                pose = review['keypoints'][index]
                dx, dy = (pose[wrist][axis] - pose[shoulder][axis] for axis in (0, 1))
                motion[index] = [1, ratio, dx * (1 if hand == 'left' else -1), dy]
        times = np.arange(len(motion)) / hz
        offsets = np.array([round(offset * hz) for offset in OFFSETS])
        padded = np.pad(motion, ((-offsets[0], offsets[-1]), (0, 0)))
        windows = padded[np.arange(len(motion))[:, None] + offsets - offsets[0]]
        usable = windows[:, :, 0].sum(axis=1) >= 3
        distance = np.min(np.abs(times[:, None] - marks[hand]), axis=1) if marks[hand] else np.full(len(times), np.inf)
        yield hand, times[usable], windows[usable].reshape((-1, len(OFFSETS) * 4)), distance[usable]


def sigmoid(logits):
    return 1 / (1 + np.exp(-np.clip(logits, -40, 40)))


def fit(clips):
    rows, targets = [], []
    for _, _, features, distance in clips:
        include = (distance <= .1) | (distance >= .3)
        rows.extend(features[include])
        targets.extend(distance[include] <= .1)
    x, y = np.asarray(rows), np.asarray(targets, dtype=float)
    positives = y.sum()
    if not 0 < positives < len(y):
        raise ValueError('Training needs visible throws and background frames.')
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), .01)
    x = np.column_stack((np.ones(len(y)), (x - center) / scale))
    balance = np.where(y > 0, .5 / positives, .5 / (len(y) - positives))
    weights = np.zeros(x.shape[1])
    for _ in range(250):
        gradient = x.T @ ((sigmoid(x @ weights) - y) * balance)
        gradient[1:] += .02 * weights[1:]
        weights -= .1 * gradient
    return center, scale, weights


def predict(rows, model):
    center, scale, weights = model
    events = {hand: [] for hand in ARM}
    for hand, times, features, _ in rows:
        probabilities = sigmoid((features - center) / scale @ weights[1:] + weights[0])
        for index in np.argsort(-probabilities, kind='stable'):
            if probabilities[index] < .5:
                break
            time = float(times[index])
            if all(abs(time - selected) >= .35 for selected in events[hand]):
                events[hand].append(time)
        events[hand].sort()
    return events


def evaluate(reviews, model):
    matched = detected = marked = 0
    for review in reviews:
        predictions = predict(examples(review), model)
        _, marks = prepare(review)
        for hand, events in predictions.items():
            detected += len(events)
            marked += len(marks[hand])
            index = 0
            for time in marks[hand]:
                while index < len(events) and events[index] < time - .3:
                    index += 1
                if index < len(events) and events[index] <= time + .3:
                    matched += 1
                    index += 1
    return {'matched': matched, 'missed': marked - matched, 'extra': detected - matched,
            'precision': matched / detected if detected else None,
            'recall': matched / marked if marked else None,
            'f1': 2 * matched / (detected + marked) if detected + marked else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('--output', type=Path, required=True, help='New JSON file for learned weights and metrics')
    args = parser.parse_args()
    export = json.loads(args.export.read_text(encoding='utf-8-sig'))
    if export.get('schemaVersion') != 1:
        parser.error('Expected a version 1 throw review export.')
    reviews = export['reviews']
    people = sorted({review['personId'] for review in reviews})
    if len(people) < 2:
        parser.error('At least two boxers are required for held-out evaluation.')
    results = []
    for person in people:
        test = [review for review in reviews if review['personId'] == person]
        model = fit(row for review in reviews if review['personId'] != person for row in examples(review))
        results.append({'heldOutPerson': person, 'baseline': score([prepare(review) for review in test], (.93, .82, .35)),
                        'learned': evaluate(test, model)})
    center, scale, weights = fit(row for review in reviews for row in examples(review))
    artifact = {'schemaVersion': 1, 'poseModel': 'mediapipe-lite-float16-v1', 'offsetsSeconds': OFFSETS,
                'featureOrder': ['usable', 'extensionRatio', 'mirroredWristDx', 'wristDy'],
                'center': center.tolist(), 'scale': scale.tolist(), 'intercept': float(weights[0]),
                'weights': weights[1:].tolist(), 'heldOutResults': results}
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(artifact, output, indent=2, allow_nan=False)
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
