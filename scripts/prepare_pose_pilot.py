"""Build a local keypoint pilot from a CSV of consented drill clips."""

import argparse
import csv
import json
import random
from bisect import bisect_left, bisect_right
from math import hypot, isfinite
from pathlib import Path

from app.pose_analysis import MAX_ROUND_SECONDS, analyze_video


def export_clip(video, model, clip, output):
    frames = []

    def record(time, points, aspect):
        raw = [[p.x, p.y, p.z, p.visibility] if all(map(isfinite, (p.x, p.y, p.z, p.visibility)))
               else None for p in points.values()]
        normalized = [None] * len(raw)
        if len(raw) > 24 and all(raw[i] and raw[i][3] >= .65 for i in (11, 12, 23, 24)):
            shoulder_width = hypot((raw[11][0] - raw[12][0]) * aspect, raw[11][1] - raw[12][1])
            if shoulder_width >= .01:
                hip_x, hip_y, hip_z = [(raw[23][i] + raw[24][i]) / 2 for i in range(3)]
                normalized = [
                    [(p[0] - hip_x) * aspect / shoulder_width, (p[1] - hip_y) / shoulder_width,
                     (p[2] - hip_z) * aspect / shoulder_width, p[3]] if p else None for p in raw
                ]
        frames.append({'time': time, 'raw': raw, 'normalized': normalized})

    result = analyze_video(video, model, max_seconds=MAX_ROUND_SECONDS, sample_hz=30, on_pose=record)
    summary = result['round_summary']
    times = [frame['time'] for frame in frames]
    windows = []
    for index, event in enumerate(summary.get('events', []), 1):
        center = event['time']
        start = max(0.0, center - .25)
        end = min(times[-1], center + .25)
        windows.append({
            'window_id': f"{clip['clip_id']}:{index}", 'clip_id': clip['clip_id'],
            'hand': event['hand'], 'center': center, 'start': start, 'end': end,
            'first_frame': bisect_left(times, start), 'stop_frame': bisect_right(times, end),
            'label': '',
        })
    output.write_text(json.dumps({
        'schema_version': 1, 'clip': clip, 'duration_seconds': result['duration_seconds'],
        'counter_quality': summary['quality'], 'frames': frames, 'windows': windows,
    }, allow_nan=False), encoding='utf-8')
    return windows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='CSV with clip_id, video, person_id, session_id, stance')
    parser.add_argument('output', type=Path, help='New output directory')
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--limit', type=int, default=500)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if not args.model.is_file() or args.limit < 1:
        parser.error('Provide an existing pose model and a positive clip limit.')
    fields = ('clip_id', 'video', 'person_id', 'session_id', 'stance')
    with args.manifest.open(newline='', encoding='utf-8-sig') as source:
        reader = csv.DictReader(source)
        if not set(fields).issubset(reader.fieldnames or []):
            parser.error('Manifest must contain ' + ', '.join(fields))
        clips = [{field: (row[field] or '').strip() for field in fields} for row in reader]
    ids = {clip['clip_id'] for clip in clips}
    if not clips or len(ids) != len(clips) or any(
        not all(clip[field] for field in fields[:-1]) or clip['stance'] not in ('orthodox', 'southpaw', '')
        for clip in clips
    ):
        parser.error('Provide unique clip IDs, video paths, person and session IDs, and a valid or blank stance.')
    selected = random.Random(args.seed).sample(sorted(clips, key=lambda clip: clip['clip_id']),
                                               min(args.limit, len(clips)))
    args.output.mkdir(parents=True)
    labels = ['window_id', 'clip_id', 'hand', 'center', 'start', 'end', 'first_frame', 'stop_frame', 'label']
    failures = 0
    with (args.output / 'labels.csv').open('w', newline='', encoding='utf-8') as label_file, (
        args.output / 'clips.csv'
    ).open('w', newline='', encoding='utf-8') as clip_file:
        label_writer = csv.DictWriter(label_file, fieldnames=labels)
        clip_writer = csv.DictWriter(clip_file, fieldnames=[*fields, 'keypoints', 'error'])
        label_writer.writeheader()
        clip_writer.writeheader()
        for index, clip in enumerate(selected, 1):
            filename = f'{index:04d}.json'
            try:
                windows = export_clip(args.manifest.parent / clip['video'], args.model,
                                      clip, args.output / filename)
            except (RuntimeError, ValueError) as exc:
                failures += 1
                clip_writer.writerow({**clip, 'error': str(exc)})
                continue
            label_writer.writerows(windows)
            clip_writer.writerow({**clip, 'keypoints': filename})
    print(f'Exported {len(selected) - failures}/{len(selected)} clips to {args.output}.')
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
