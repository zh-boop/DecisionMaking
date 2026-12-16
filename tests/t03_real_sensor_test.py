#!/usr/bin/env python3
"""T03 verification using the robot's REAL front laser (/scan_front_raw).

Subscribes to the real LaserScan topic and to the three perception-action
status topics, verifies that the laser is publishing live data, checks whether
perception detected an object, and writes a PASS/FAIL report plus raw status
samples to a log file for post-run inspection.

perception_node reads /scan_front_raw exactly as it does in the Gazebo
scenario from Assignment 4.
"""

import os
import math
import sys
import time
from datetime import datetime

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node

from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

LOG_PATH = os.path.expanduser("~/ssy236_ws/tests/t03_real_sensor_log.txt")
NODE_LOG_DIR = '/tmp/t03_real_node_logs'
COLLECT_SECONDS = 25.0
STATUS_TOPICS = ['/perception/status', '/pointing/status', '/grasp/status']

report = []


def emit(line=''):
    print(line)
    report.append(str(line))


class RealSensorCollector(Node):
    def __init__(self):
        super().__init__('t03_real_sensor_collector')
        self.scan_count = 0
        self.finite_scan_count = 0
        self.min_distance = None
        self.max_finite_in_scan = 0
        self.status = {topic: [] for topic in STATUS_TOPICS}

        self.create_subscription(LaserScan, '/scan_front_raw', self.on_scan, 10)
        for topic in STATUS_TOPICS:
            self.create_subscription(
                String, topic,
                lambda msg, t=topic: self.on_status(t, str(msg.data)), 10)

    def on_scan(self, msg):
        self.scan_count += 1
        finite = [r for r in msg.ranges
                  if math.isfinite(r) and r > 0.0]
        self.max_finite_in_scan = max(self.max_finite_in_scan, len(finite))
        if finite:
            self.finite_scan_count += 1
            nearest = min(finite)
            if self.min_distance is None or nearest < self.min_distance:
                self.min_distance = nearest

    def on_status(self, topic, data):
        history = self.status[topic]
        if not history or history[-1] != data:
            history.append(data)

    def joined(self, topic):
        return '\n'.join(self.status.get(topic, []))


def write_log(collector, node_logs):
    try:
        with open(LOG_PATH, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(report) + '\n')
            fh.write('\n' + '=' * 70 + '\nREAL SENSOR + STATUS DETAILS\n'
                     + '=' * 70 + '\n')
            fh.write('laser messages received : %d\n' % collector.scan_count)
            fh.write('scans with finite range: %d\n'
                     % collector.finite_scan_count)
            fh.write('nearest finite range   : %s\n'
                     % ('%.2f m' % collector.min_distance
                        if collector.min_distance is not None else 'none'))
            fh.write('max finite points/scan : %d\n\n'
                     % collector.max_finite_in_scan)
            for topic in STATUS_TOPICS:
                fh.write('---- %s ----\n%s\n\n'
                         % (topic, collector.joined(topic) or '<no output>'))
            for name, text in node_logs.items():
                fh.write('\n---- node %s ----\n%s\n'
                         % (name, text if text else '<no output>'))
    except Exception as exc:
        print('WARNING: could not write log: %s' % exc)


def main():
    rclpy.init()
    collector = RealSensorCollector()
    executor = SingleThreadedExecutor()
    executor.add_node(collector)

    emit('=' * 70)
    emit(' T03 - REAL SENSOR PERCEPTION-ACTION LOOP TEST')
    emit(' Generated: %s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    emit(' Laser topic: /scan_front_raw (Gazebo TIAGo front laser)')
    emit('=' * 70)
    emit('Collecting real laser + status for %.0f seconds ...'
         % COLLECT_SECONDS)

    deadline = time.time() + COLLECT_SECONDS
    while time.time() < deadline:
        executor.spin_once(timeout_sec=0.2)

    emit('')
    emit('-' * 70)
    emit('RESULTS')
    emit('-' * 70)

    results = []

    # 1. Real sensor link: the Gazebo laser must publish LaserScan messages.
    sensor_ok = collector.scan_count > 0
    sensor_detail = ('laser_msgs=%d, scans_with_finite=%d, nearest=%s'
                     % (collector.scan_count, collector.finite_scan_count,
                        ('%.2f m' % collector.min_distance
                         if collector.min_distance is not None else 'none')))
    results.append(('T03 / real sensor /scan_front_raw', sensor_ok,
                    sensor_detail))

    # 2. Perception: object detected (needs a finite cluster in the scene).
    per = collector.joined('/perception/status')
    per_ok = 'object detected' in per
    if per_ok:
        per_detail = per.split('\n')[0]
    elif 'no_object' in per:
        per_detail = ('no_object (laser alive but no cluster in range; '
                      'move the robot/bowl in front of the laser)')
    else:
        per_detail = 'no perception status output'
    results.append(('T03 / perception (real laser)', per_ok, per_detail))

    # 3. Pointing manipulation skill.
    point = collector.joined('/pointing/status')
    point_ok = 'pointing towards' in point
    results.append(('T03 / pointing manipulation', point_ok,
                    point.split('\n')[0] if point_ok else 'no pointing status'))

    # 4. Optional grasping.
    grasp = collector.joined('/grasp/status')
    grasp_ok = 'grasp executed' in grasp
    results.append(('T03 / grasping (optional +5)', grasp_ok,
                    grasp.split('\n')[0] if grasp_ok else 'no grasp status'))

    passed = 0
    for label, ok, detail in results:
        if ok:
            passed += 1
        emit('%-34s %-4s  %s' % (label, 'PASS' if ok else 'FAIL', detail))
    emit('-' * 70)
    emit('TOTAL: %d/%d checks passed.' % (passed, len(results)))
    emit('NOTE: perception/pointing/grasp require a visible object cluster in '
         'the real laser.')
    emit('      If they FAIL while the sensor check PASSES, the Gazebo scene '
         'has no object in front of the robot.')
    emit('=' * 70)

    node_logs = {}
    for name in ['perception_node', 'pointing_node', 'grasp_node']:
        path = '%s/%s.log' % (NODE_LOG_DIR, name)
        try:
            text = open(path, encoding='utf-8', errors='replace').read().strip()
        except Exception:
            text = '<log missing>'
        node_logs[name] = text

    executor.remove_node(collector)
    collector.destroy_node()
    rclpy.shutdown()

    write_log(collector, node_logs)
    emit('Log saved to %s' % LOG_PATH)
    return 0


if __name__ == '__main__':
    sys.exit(main())
