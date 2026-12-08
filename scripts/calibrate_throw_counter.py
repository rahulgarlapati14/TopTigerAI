"""Tune extension-counter thresholds on reviewed browser exports."""

import argparse
import json
from itertools import product
from pathlib import Path

from app.pose_analysis import ARM, Point, count_extension_cycles, extension_ratio


def prepare(review):
    samples = {hand: [] for hand in ARM}
    for index, pose in enumerate(review['keypoints']):
        points = {i: Point(pose[i][0], pose[i][1], pose[i][3])
                  for i in {joint for joints in ARM.values() for joint in joints}
                  if pose and pose[i] and all(value is not None for value in pose[i][:4])}
        for hand in ARM:
            samples[hand].append((index / review['sampleHz'], extension_ratio(points, hand)))
    return samples, {hand: sorted(mark['time'] for mark in review['manual'] if mark['hand'] == hand)
                     for hand in ARM}


def score(reviews, settings):
    matched = predicted = marked = 0
    for samples, expected in reviews:
        for hand in ARM:
            events = count_extension_cycles(samples[hand], *settings)
            predicted += len(events)
            marked += len(expected[hand])
            index = 0
            for time in expected[hand]:
                while index < len(events) and events[index] < time - .3:
                    index += 1
                if index < len(events) and events[index] <= time + .3:
                    matched += 1
                    index += 1
    return {'matched': matched, 'missed': marked - matched, 'extra': predicted - matched,
            'precision': matched / predicted if predicted else None,
            'recall': matched / marked if marked else None,
            'f1': 2 * matched / (predicted + marked) if predicted + marked else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('--holdout-person', required=True, help='Person ID excluded from calibration')
    args = parser.parse_args()
    export = json.loads(args.export.read_text(encoding='utf-8-sig'))
    if export.get('schemaVersion') != 1:
        parser.error('Expected a version 1 throw review export.')
    training = [prepare(review) for review in export['reviews'] if review['personId'] != args.holdout_person]
    holdout = [prepare(review) for review in export['reviews'] if review['personId'] == args.holdout_person]
    if not all(any(any(expected.values()) for _, expected in group) for group in (training, holdout)):
        parser.error('Calibration and holdout each require at least one manually marked throw.')
    baseline = (.93, .82, .35)
    grid = product((.87, .9, .93, .96), (.75, .80, .82, .85), (.25, .35, .45))
    best = max([baseline, *grid], key=lambda settings: score(training, settings)['f1'])
    print(json.dumps({
        'thresholds': dict(zip(('extend', 'reset', 'minimumIntervalSeconds'), best)),
        'calibration': score(training, best),
        'holdoutBaseline': score(holdout, baseline), 'holdoutCalibrated': score(holdout, best),
    }, indent=2))


if __name__ == '__main__':
    main()
