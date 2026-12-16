#!/usr/bin/env python3
"""Point TIAGo head down so the front camera sees the table-top object."""
import sys
import time
import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from control_msgs.action import FollowJointTrajectory
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint


def main():
    pitch = float(sys.argv[1]) if len(sys.argv) > 1 else -0.55
    rclpy.init()
    n = Node('look_down')
    client = ActionClient(n, FollowJointTrajectory,
                          '/head_controller/follow_joint_trajectory')
    print('LOOKDOWN: waiting for head_controller action ...')
    if not client.wait_for_server(timeout_sec=10.0):
        print('LOOKDOWN FAIL: no head_controller action')
        n.destroy_node(); rclpy.shutdown(); return 1

    traj = JointTrajectory()
    traj.joint_names = ['head_1_joint', 'head_2_joint']
    pt = JointTrajectoryPoint()
    pt.positions = [0.0, pitch]
    pt.time_from_start.sec = 2
    traj.points = [pt]
    goal = FollowJointTrajectory.Goal()
    goal.trajectory = traj
    print('LOOKDOWN: sending head_2_joint=%.2f rad' % pitch)
    fut = client.send_goal_async(goal)
    for _ in range(50):
        rclpy.spin_once(n, timeout_sec=0.1)
        if fut.done():
            break
    gh = fut.result()
    if gh is None or not gh.accepted:
        print('LOOKDOWN FAIL: goal rejected')
        n.destroy_node(); rclpy.shutdown(); return 1
    # wait for result
    rfut = gh.get_result_async()
    for _ in range(60):
        rclpy.spin_once(n, timeout_sec=0.1)
        if rfut.done():
            break
    res = rfut.result()
    code = res.result.error_code if res else -1
    print('LOOKDOWN: done error_code=%s' % code)
    n.destroy_node(); rclpy.shutdown()
    return 0 if code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
