#!/usr/bin/env python3
"""T03 verification using the TIAGo HEAD CAMERA + OpenCV colour detection.

Subscribes to the real /head_front_camera/rgb/image_raw topic (to prove the
camera is publishing live images) and to the three perception-action status
topics. Writes a PASS/FAIL report plus raw status samples to a log file.
"""

import math
import os
import sys
import time
from datetime import datetime

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node

from geometry_msgs.msg import PointStamped
from sensor_msgs.msg import Image
from std_msgs.msg import String

try:
    from gazebo_msgs.msg import ModelStates
    GAZEBO_MSGS_OK = True
except Exception:
    ModelStates = None
    GAZEBO_MSGS_OK = False

LOG_PATH = os.path.expanduser("~/ssy236_ws/tests/t03_camera_log.txt")
NODE_LOG_DIR = '/tmp/t03_camera_node_logs'
COLLECT_SECONDS = float(os.environ.get('T03_COLLECT_SECONDS', '40.0'))
CAMERA_TOPIC = '/head_front_camera/rgb/image_raw'
STATUS_TOPICS = ['/perception/status', '/pointing/status', '/grasp/status',
                 '/grasp/action_status']
MODEL_STATES_TOPIC = '/gazebo/model_states'
# A resting object's Z is constant; a gripped object is lifted. This is the
# objective proof that a grasp made physical contact (not just error_code=0).
LIFT_THRESHOLD = 0.05  # metres
# Ignore static scene models; keep only grippable objects (bowl / coke_can).
IGNORE_MODEL_WORDS = ('tiago', 'ground', 'plane', 'table', 'robot', 'sun',
                      'camera', 'odom', 'map', 'wall', 'grass', 'floor')

report = []


def emit(line=''):
    print(line)
    report.append(str(line))


class CameraCollector(Node):
    def __init__(self):
        super().__init__('t03_camera_collector')
        self.image_count = 0
        self.target3d_count = 0
        self.target3d_last = '<none>'
        self.status = {topic: [] for topic in STATUS_TOPICS}
        self.model_states_count = 0
        # name -> {'z0': first_z, 'zmin': min_z, 'zmax': max_z, 'zlast': last_z}
        self.model_z = {}
        # Last full world pose of grippable objects and the robot, for
        # cross-checking the TF-based grasp point against the real position.
        self.object_pose = {}
        self.robot_pose = None
        self.create_subscription(Image, CAMERA_TOPIC, self.on_image, 10)
        self.create_subscription(PointStamped, '/perception/target3d',
                                 self.on_target3d, 10)
        if GAZEBO_MSGS_OK:
            self.create_subscription(
                ModelStates, MODEL_STATES_TOPIC, self.on_model_states, 10)
        for topic in STATUS_TOPICS:
            self.create_subscription(
                String, topic,
                lambda msg, t=topic: self.on_status(t, str(msg.data)), 10)

    def on_image(self, msg):
        self.image_count += 1

    def on_target3d(self, msg):
        self.target3d_count += 1
        self.target3d_last = ('%s: (%.2f, %.2f, %.2f)'
                              % (msg.header.frame_id, msg.point.x,
                                 msg.point.y, msg.point.z))

    def on_model_states(self, msg):
        """Track each grippable object's Z over time to detect a real lift."""
        self.model_states_count += 1
        target_names = ('bowl', 'coke_can', 'beer')
        for name, pose in zip(msg.name, msg.pose):
            low = name.lower()
            if any(word in low for word in IGNORE_MODEL_WORDS):
                continue
            z = float(pose.position.z)
            rec = self.model_z.get(name)
            if rec is None:
                self.model_z[name] = {'z0': z, 'zmin': z,
                                      'zmax': z, 'zlast': z}
            else:
                rec['zmin'] = min(rec['zmin'], z)
                rec['zmax'] = max(rec['zmax'], z)
                rec['zlast'] = z
            if any(t in low for t in target_names):
                self.object_pose[name] = (float(pose.position.x),
                                          float(pose.position.y), z)
            if self.robot_pose is None and 'tiago' in low:
                q = pose.orientation
                yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
                self.robot_pose = (float(pose.position.x),
                                   float(pose.position.y), yaw)

    def lifted_objects(self):
        """Return objects whose Z rose above the threshold during the run."""
        lifted = []
        for name, rec in self.model_z.items():
            rise = rec['zlast'] - rec['z0']
            peak = rec['zmax'] - rec['z0']
            if peak >= LIFT_THRESHOLD:
                lifted.append((name, rec['z0'], rec['zmax'],
                               rec['zlast'], rise, peak))
        return lifted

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
            fh.write('\n' + '=' * 70 + '\nCAMERA + STATUS DETAILS\n' + '=' * 70 + '\n')
            fh.write('camera images received : %d\n' % collector.image_count)
            fh.write('3D targets received   : %d (%s)\n\n'
                     % (collector.target3d_count, collector.target3d_last))
            fh.write('model_states samples : %d\n'
                     % collector.model_states_count)
            if collector.model_z:
                fh.write('---- tracked objects (z0 -> zmax -> zlast) ----\n')
                for name, rec in sorted(collector.model_z.items()):
                    fh.write('  %-20s z0=%.3f zmax=%.3f zlast=%.3f '
                             'peak_rise=%.3f\n'
                             % (name, rec['z0'], rec['zmax'], rec['zlast'],
                                rec['zmax'] - rec['z0']))
            else:
                fh.write('  (no grippable objects seen in /gazebo/model_states)\n')
            fh.write('\n')
            # Cross-check: where the objects really are in the robot base frame.
            # This is DIAGNOSTIC ONLY -- the grasp node localisation stays on TF.
            fh.write('---- ground truth (diagnostic only, NOT used by grasp) ----\n')
            rp = collector.robot_pose
            if rp is not None:
                fh.write('  robot tiago world = (%.2f, %.2f) yaw=%.2f\n'
                         % (rp[0], rp[1], rp[2]))
            else:
                fh.write('  robot pose not found in model_states\n')
            for name, (wx, wy, wz) in sorted(collector.object_pose.items()):
                if rp is not None:
                    dx, dy = wx - rp[0], wy - rp[1]
                    c, s = math.cos(rp[2]), math.sin(rp[2])
                    bx = c * dx + s * dy
                    by = -s * dx + c * dy
                    fh.write('  %-12s world=(%.2f,%.2f,%.2f) '
                             'in_base=(%.2f,%.2f,%.2f)\n'
                             % (name, wx, wy, wz, bx, by, wz))
                else:
                    fh.write('  %-12s world=(%.2f,%.2f,%.2f)\n'
                             % (name, wx, wy, wz))
            fh.write('\n')
            for topic in STATUS_TOPICS:
                fh.write('---- %s ----\n%s\n\n'
                         % (topic, collector.joined(topic) or '<no output>'))
            for name, text in node_logs.items():
                fh.write('\n---- node %s ----\n%s\n' % (name, text or '<no output>'))
    except Exception as exc:
        print('WARNING: could not write log: %s' % exc)


def main():
    rclpy.init()
    collector = CameraCollector()
    executor = SingleThreadedExecutor()
    executor.add_node(collector)

    emit('=' * 70)
    emit(' T03 - HEAD CAMERA PERCEPTION-ACTION LOOP TEST')
    emit(' Generated: %s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    emit(' Camera topic: %s' % CAMERA_TOPIC)
    emit('=' * 70)
    emit('Collecting camera + status for %.0f seconds ...' % COLLECT_SECONDS)

    deadline = time.time() + COLLECT_SECONDS
    while time.time() < deadline:
        executor.spin_once(timeout_sec=0.2)

    emit('')
    emit('-' * 70)
    emit('RESULTS')
    emit('-' * 70)

    results = []
    cam_ok = collector.image_count > 0
    results.append(('T03 / real sensor /head_front_camera', cam_ok,
                    'images=%d' % collector.image_count))

    results.append(('T03 / camera 3D target', collector.target3d_count > 0,
                    'count=%d last=%s'
                    % (collector.target3d_count, collector.target3d_last)))

    per = collector.joined('/perception/status')
    per_ok = 'object detected' in per
    per_detail = per.split('\n')[0] if per_ok else (
        'no_object (put a red can / light bowl in camera view)' if per
        else 'no perception status output')
    results.append(('T03 / perception (camera+OpenCV)', per_ok, per_detail))

    point = collector.joined('/pointing/status')
    point_ok = 'pointing towards' in point
    results.append(('T03 / pointing manipulation', point_ok,
                    point.split('\n')[0] if point_ok else 'no pointing status'))

    grasp = collector.joined('/grasp/status')
    grasp_ok = 'grasp executed' in grasp
    results.append(('T03 / grasping signal (optional +5)', grasp_ok,
                    grasp.split('\n')[0] if grasp_ok else 'no grasp status'))

    action = collector.joined('/grasp/action_status')
    action_lines = action.split('\n')
    action_ok = 'VISIBLE GRASP COMPLETE' in action
    action_detail = action_lines[-1] if action else (
        'no /grasp/action_status output')
    if action_ok:
        action_detail = [line for line in action_lines
                         if 'VISIBLE GRASP COMPLETE' in line][0]
    results.append(('T03 / VISIBLE grasp action (+5)', action_ok,
                    action_detail))

    # Objective physical-contact check: did any object actually rise?
    lifted = collector.lifted_objects()
    if collector.model_states_count == 0:
        obj_ok = False
        obj_detail = ('no /gazebo/model_states data '
                      '(cannot verify physical contact)')
    elif lifted:
        obj_ok = True
        name, z0, zmax, zlast, rise, peak = lifted[0]
        obj_detail = ('%s lifted z %.2f -> %.2f (rise %.2f m)'
                      % (name, z0, zmax, peak))
    else:
        obj_ok = False
        obj_detail = ('no object Z rise >= %.2f m; gripper closed but '
                      'nothing was picked up' % LIFT_THRESHOLD)
    results.append(('T03 / OBJECT actually lifted (real contact)', obj_ok,
                    obj_detail))

    passed = 0
    for label, ok, detail in results:
        if ok:
            passed += 1
        emit('%-36s %-4s  %s' % (label, 'PASS' if ok else 'FAIL', detail))
    emit('-' * 70)
    emit('TOTAL: %d/%d checks passed.' % (passed, len(results)))
    emit('')
    emit('---- perception data source (real vs estimated) ----')
    per_lines = [line for line in per.split('\n') if 'object detected' in line]
    if per_lines:
        emit('  %s' % per_lines[-1])
    else:
        emit('  (no "object detected" status; see node logs)')
    emit('  See node moveit_grasp_node for TF cam/point/ray, depth_valid,')
    emit('  ray/plane intersection and base-advance steps.')
    emit('NOTE: perception needs a red can or light bowl inside the camera view.')
    emit('NOTE: "OBJECT actually lifted" is the real grasp proof (Z rise in')
    emit('      /gazebo/model_states); VISIBLE grasp action only proves the')
    emit('      trajectory ran, which can succeed while grasping empty air.')
    emit('=' * 70)

    node_logs = {}
    for name in ['camera_perception_node', 'pointing_node', 'grasp_node',
                 'moveit_grasp_node']:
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
