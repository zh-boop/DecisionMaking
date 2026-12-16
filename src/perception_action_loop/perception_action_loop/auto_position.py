#!/usr/bin/env python3
"""Drive TIAGo in front of a target object so the head camera can see it.

This REPLACES the manual teleop step in t03_camera_test.sh. It uses the
object's pose from /gazebo/model_states ONLY to navigate the base to a
stand-off point (like a human driving with the keyboard would). The actual
grasp point is still computed by the camera perception node from real depth
and real intrinsics -- no ground-truth pose is fed to the grasp planner.

Usage (in WSL, with Gazebo already running):
    python3 auto_position.py --object bowl --standoff 0.55
"""
import argparse
import math
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from gazebo_msgs.msg import ModelStates


def yaw_from_quat(q):
    siny = 2.0 * (q.w * q.z + q.x * q.y)
    cosy = 1.0 - 2.0 * (q.y * q.y + q.z * q.z)
    return math.atan2(siny, cosy)


def ang_diff(a, b):
    """Shortest signed angular difference a - b, wrapped to [-pi, pi]."""
    d = a - b
    while d > math.pi:
        d -= 2.0 * math.pi
    while d < -math.pi:
        d += 2.0 * math.pi
    return d


class AutoPosition(Node):
    def __init__(self, obj_name, standoff, target_yaw_tol, dist_tol,
                 max_time, cmd_topic):
        super().__init__('t03_auto_position')
        self.obj_name = obj_name.lower()
        self.standoff = standoff
        self.yaw_tol = target_yaw_tol
        self.dist_tol = dist_tol
        self.max_time = max_time
        self.obj_xy = None
        self.robot_xy = None
        self.robot_yaw = None
        self.pub = self.create_publisher(Twist, cmd_topic, 10)
        self.create_subscription(
            ModelStates, '/gazebo/model_states', self.states_cb, 10)

    def states_cb(self, msg):
        for name, pose in zip(msg.name, msg.pose):
            key = name.lower()
            if key == self.obj_name and self.obj_xy is None:
                self.obj_xy = (pose.position.x, pose.position.y)
            if key in ('tiago', 'robot', 'mobile_base'):
                self.robot_xy = (pose.position.x, pose.position.y)
                self.robot_yaw = yaw_from_quat(pose.orientation)

    def stop(self):
        self.pub.publish(Twist())

    def run(self):
        print('AUTOPOS: waiting for model_states (%s + robot) ...' % self.obj_name)
        t0 = time.time()
        while (self.obj_xy is None or self.robot_xy is None) and \
                time.time() - t0 < 15.0:
            rclpy.spin_once(self, timeout_sec=0.2)
        if self.obj_xy is None:
            print('AUTOPOS FAIL: object %s not in model_states' % self.obj_name)
            return False
        if self.robot_xy is None:
            print('AUTOPOS FAIL: robot pose unknown')
            return False

        print('AUTOPOS: object=(%.2f,%.2f) robot=(%.2f,%.2f) yaw=%.1fdeg'
              % (self.obj_xy[0], self.obj_xy[1],
                 self.robot_xy[0], self.robot_xy[1],
                 math.degrees(self.robot_yaw)))

        # Desired stand-off point: `standoff` metres before the object along
        # the robot->object line, so the object stays in view at arm reach.
        dx = self.obj_xy[0] - self.robot_xy[0]
        dy = self.obj_xy[1] - self.robot_xy[1]
        dist = math.hypot(dx, dy)
        target_yaw = math.atan2(dy, dx)

        cmd = Twist()
        t0 = time.time()
        phase = 'turn'
        while time.time() - t0 < self.max_time:
            # refresh robot pose from model_states each loop
            rclpy.spin_once(self, timeout_sec=0.05)

            dx = self.obj_xy[0] - self.robot_xy[0]
            dy = self.obj_xy[1] - self.robot_xy[1]
            dist = math.hypot(dx, dy)
            desired_yaw = math.atan2(dy, dx)
            yaw_err = ang_diff(desired_yaw, self.robot_yaw)

            # Stop driving when within standoff distance and facing the object.
            if abs(dist - self.standoff) < self.dist_tol and \
                    abs(yaw_err) < self.yaw_tol:
                phase = 'done'

            if phase == 'done':
                self.stop()
                print('AUTOPOS OK: final dist=%.2f m yaw_err=%.1fdeg'
                      % (dist, math.degrees(yaw_err)))
                return True

            # Turn first if badly misaligned; otherwise drive while correcting.
            if abs(yaw_err) > 0.35:
                cmd.linear.x = 0.0
                cmd.angular.z = max(-0.5, min(0.5, 1.2 * yaw_err))
            else:
                forward = 1 if dist > self.standoff else -1
                cmd.linear.x = forward * 0.18
                cmd.angular.z = max(-0.4, min(0.4, 1.0 * yaw_err))
            self.pub.publish(cmd)
            time.sleep(0.1)

        self.stop()
        print('AUTOPOS TIMEOUT: dist=%.2f yaw_err=%.1fdeg'
              % (dist, math.degrees(yaw_err)))
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--object', default='bowl')
    ap.add_argument('--standoff', type=float, default=0.55)
    ap.add_argument('--yaw-tol', type=float, default=0.12)
    ap.add_argument('--dist-tol', type=float, default=0.12)
    ap.add_argument('--max-time', type=float, default=30.0)
    ap.add_argument('--cmd-topic',
                    default='/mobile_base_controller/cmd_vel_unstamped')
    args = ap.parse_args()

    rclpy.init()
    node = AutoPosition(args.object, args.standoff, args.yaw_tol,
                        args.dist_tol, args.max_time, args.cmd_topic)
    ok = False
    try:
        ok = node.run()
    finally:
        node.stop()
        node.destroy_node()
        rclpy.shutdown()
    raise SystemExit(0 if ok else 1)


if __name__ == '__main__':
    main()
