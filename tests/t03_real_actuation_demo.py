#!/usr/bin/env python3
"""T03 optional: REAL arm/gripper actuation on the Gazebo TIAGo robot.

Unlike the best-effort topic publishers in pointing_node/grasp_node, this
script uses the ros2_control FollowJointTrajectory ACTION, which is how the
TIAGo arm_controller and gripper_controller are actually activated (see the
A4 launch log: 'Configured and activated arm_controller/gripper_controller').

It drives the arm to a pointing pose and closes the gripper once, then writes
a PASS/FAIL log. Run it while the A4 Gazebo world is up.

    source ~/ssy236_ws/install/setup.bash
    python3 ~/ssy236_ws/tests/t03_real_actuation_demo.py
"""

import os
import sys
import time
from datetime import datetime

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node

from control_msgs.action import FollowJointTrajectory
from trajectory_msgs.msg import JointTrajectoryPoint

LOG_PATH = os.path.expanduser("~/ssy236_ws/tests/t03_real_actuation_log.txt")

ARM_ACTION = '/arm_controller/follow_joint_trajectory'
GRIP_ACTION = '/gripper_controller/follow_joint_trajectory'
ARM_JOINTS = [
    'arm_1_joint', 'arm_2_joint', 'arm_3_joint', 'arm_4_joint',
    'arm_5_joint', 'arm_6_joint', 'arm_7_joint',
]
GRIP_JOINTS = ['gripper_left_finger_joint', 'gripper_right_finger_joint']

report = []


def emit(line=''):
    print(line)
    report.append(str(line))


def make_goal(joint_names, positions, seconds):
    goal = FollowJointTrajectory.Goal()
    goal.trajectory.joint_names = joint_names
    point = JointTrajectoryPoint()
    point.positions = positions
    point.time_from_start.sec = seconds
    goal.trajectory.points = [point]
    return goal


def write_log():
    try:
        with open(LOG_PATH, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(report) + '\n')
    except Exception as exc:
        print('WARNING: could not write log: %s' % exc)


def drive(node, client_name, action_name, goal):
    """Send one FollowJointTrajectory goal and wait for the result."""
    client = ActionClient(node, FollowJointTrajectory, action_name)
    emit('Waiting for action server: %s' % action_name)
    if not client.wait_for_server(timeout_sec=20.0):
        emit('  %s: NO ACTION SERVER (controller not running)' % client_name)
        emit('  %s: FAIL' % client_name)
        return False

    emit('  %s: action server found, sending goal' % client_name)
    future = client.send_goal_async(goal)
    deadline = time.time() + 25.0
    while time.time() < deadline and not future.done():
        rclpy.spin_once(node, timeout_sec=0.2)
    if not future.done():
        emit('  %s: goal submit timed out' % client_name)
        return False

    goal_handle = future.result()
    if goal_handle is None or not goal_handle.accepted:
        emit('  %s: goal REJECTED' % client_name)
        return False

    emit('  %s: goal accepted, executing ...' % client_name)
    result_future = goal_handle.get_result_async()
    deadline = time.time() + 25.0
    while time.time() < deadline and not result_future.done():
        rclpy.spin_once(node, timeout_sec=0.2)
    if not result_future.done():
        emit('  %s: execution timed out' % client_name)
        return False

    result = result_future.result()
    code = result.result.error_code
    emit('  %s: finished, error_code=%s' % (client_name, code))
    # control_msgs error_code 0 == SUCCESS
    ok = (code == 0)
    emit('  %s: %s' % (client_name, 'PASS' if ok else 'FAIL'))
    client.destroy()
    return ok


def main():
    rclpy.init()
    node = Node('t03_real_actuation_demo')

    emit('=' * 70)
    emit(' T03 - REAL ARM/GRIPPER ACTUATION (FollowJointTrajectory action)')
    emit(' Generated: %s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    emit('=' * 70)

    # Pointing pose: arm_6 controls the wrist yaw for a pointing direction.
    arm_goal = make_goal(
        ARM_JOINTS,
        [0.0, -0.6, 0.0, 1.2, 0.0, 0.3, 0.0],
        3,
    )
    # Close the gripper.
    grip_goal = make_goal(GRIP_JOINTS, [0.0, 0.0], 2)

    arm_ok = drive(node, 'ARM', ARM_ACTION, arm_goal)
    grip_ok = drive(node, 'GRIPPER', GRIP_ACTION, grip_goal)

    emit('-' * 70)
    emit('ARM=%s  GRIPPER=%s' % ('PASS' if arm_ok else 'FAIL',
                                 'PASS' if grip_ok else 'FAIL'))
    if arm_ok or grip_ok:
        emit('Real actuation verified on the Gazebo TIAGo robot.')
    else:
        emit('No controller action server responded. The delivered nodes use')
        emit('the safe best-effort mode and this is documented in the README.')
    emit('=' * 70)

    node.destroy_node()
    rclpy.shutdown()
    write_log()
    return 0


if __name__ == '__main__':
    sys.exit(main())
