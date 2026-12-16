"""Visible grasp action node for T03 (+5 bonus).

Unlike grasp_node.py, which only publishes topics, this node drives the TIAGo
controllers through the ros2_control FollowJointTrajectory ACTION. When the
camera-based perception reports an object inside grasp_distance, it performs a
four-stage motion so the action is clearly visible in Gazebo:

    arm to approach pose -> open gripper -> arm to grasp pose -> close gripper

The trigger is edge-based: it fires only when the target changes from far to
near, so a stationary object does not send repeated action goals.

Published status topic: /grasp/action_status
"""

import math
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node

from control_msgs.action import FollowJointTrajectory
from geometry_msgs.msg import PointStamped
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectoryPoint

ARM_JOINTS = [
    'arm_1_joint', 'arm_2_joint', 'arm_3_joint', 'arm_4_joint',
    'arm_5_joint', 'arm_6_joint', 'arm_7_joint',
]
GRIP_JOINTS = ['gripper_left_finger_joint', 'gripper_right_finger_joint']

APPROACH_POSE = [0.30, -1.00, 0.0, 1.60, 0.0, -0.60, 0.0]
GRASP_POSE = [0.05, -0.75, 0.0, 1.35, 0.0, 0.20, 0.0]

STEPS = [
    ('arm', 'approach', 'arm moved to approach pose'),
    ('gripper', 'open', 'gripper opened'),
    ('arm', 'grasp', 'arm moved to grasp pose'),
    ('gripper', 'close', 'gripper closed'),
]


def make_goal(joint_names, positions, seconds):
    """Build one FollowJointTrajectory goal."""
    goal = FollowJointTrajectory.Goal()
    goal.trajectory.joint_names = list(joint_names)
    point = JointTrajectoryPoint()
    point.positions = list(positions)
    point.time_from_start.sec = int(seconds)
    goal.trajectory.points = [point]
    return goal


class GraspActionNode(Node):
    """Convert a perceived target into a visible arm/gripper action."""

    def __init__(self):
        super().__init__('t03_grasp_action_node')

        self.declare_parameter('target_topic', '/perception/target')
        self.declare_parameter('status_topic', '/grasp/action_status')
        self.declare_parameter('arm_action',
                               '/arm_controller/follow_joint_trajectory')
        self.declare_parameter('gripper_action',
                               '/gripper_controller/follow_joint_trajectory')
        self.declare_parameter('grasp_distance', 1.5)
        self.declare_parameter('reset_distance', 2.0)
        self.declare_parameter('arm_duration', 3.0)
        self.declare_parameter('gripper_duration', 2.0)
        self.declare_parameter('gripper_open_position', 0.04)
        self.declare_parameter('gripper_close_position', 0.0)

        target_topic = self.get_parameter('target_topic').value
        status_topic = self.get_parameter('status_topic').value
        arm_action = self.get_parameter('arm_action').value
        grip_action = self.get_parameter('gripper_action').value
        self.grasp_distance = float(self.get_parameter('grasp_distance').value)
        self.reset_distance = float(self.get_parameter('reset_distance').value)

        arm_seconds = int(self.get_parameter('arm_duration').value)
        grip_seconds = int(self.get_parameter('gripper_duration').value)
        open_pos = float(self.get_parameter('gripper_open_position').value)
        close_pos = float(
            self.get_parameter('gripper_close_position').value)

        self.goals = {
            ('arm', 'approach'): make_goal(
                ARM_JOINTS, APPROACH_POSE, arm_seconds),
            ('arm', 'grasp'): make_goal(
                ARM_JOINTS, GRASP_POSE, arm_seconds),
            ('gripper', 'open'): make_goal(
                GRIP_JOINTS, [open_pos, open_pos], grip_seconds),
            ('gripper', 'close'): make_goal(
                GRIP_JOINTS, [close_pos, close_pos], grip_seconds),
        }

        self.status_pub = self.create_publisher(String, status_topic, 10)
        self.target_sub = self.create_subscription(
            PointStamped, target_topic, self.target_callback, 10)

        self.arm_client = ActionClient(self, FollowJointTrajectory, arm_action)
        self.grip_client = ActionClient(self, FollowJointTrajectory, grip_action)

        self.state = 'idle'
        self.step_index = 0
        self.pending_trigger = False
        self.near = False
        self.goal_future = None
        self.result_future = None
        self.codes = []
        self.last_wait_log = 0.0

        self.timer = self.create_timer(0.5, self.tick)
        self.get_logger().info('T03 visible grasp action node ready.')
        self.get_logger().info('Arm action: %s' % arm_action)
        self.get_logger().info('Gripper action: %s' % grip_action)

    def emit_status(self, text):
        """Publish and log one grasp-action status."""
        self.status_pub.publish(String(data=text))
        self.get_logger().info(text)

    def target_callback(self, msg):
        distance = math.hypot(msg.point.x, msg.point.y)
        if distance > self.reset_distance:
            if self.near:
                self.near = False
                self.emit_status('target moved away; grasp action re-armed')
            return
        if distance <= self.grasp_distance and not self.near:
            self.near = True
            self.pending_trigger = True
            self.emit_status('grasp triggered at distance %.2f' % distance)

    def tick(self):
        now = time.monotonic()

        if self.state == 'idle':
            if self.pending_trigger:
                self.pending_trigger = False
                self.step_index = 0
                self.codes = []
                self.state = 'server'
                self.emit_status('visible grasp action requested: '
                                 'approach -> open -> grasp -> close')
            return

        kind, name, label = STEPS[self.step_index]

        if self.state == 'server':
            client = self.arm_client if kind == 'arm' else self.grip_client
            if not client.server_is_ready():
                if now - self.last_wait_log > 3.0:
                    self.last_wait_log = now
                    self.get_logger().warn(
                        'Waiting for %s action server ...' % kind)
                return
            self.goal_future = client.send_goal_async(
                self.goals[(kind, name)])
            self.state = 'goal'
            return

        if self.state == 'goal':
            if not self.goal_future.done():
                return
            handle = self.goal_future.result()
            if handle is None or not handle.accepted:
                self.emit_status('REAL GRASP FAIL: %s goal rejected' % kind)
                self.state = 'idle'
                return
            self.result_future = handle.get_result_async()
            self.state = 'result'
            return

        if self.state == 'result':
            if not self.result_future.done():
                return
            code = self.result_future.result().result.error_code
            self.codes.append(code)
            self.emit_status('%s, error_code=%d' % (label, code))
            if code != 0:
                self.emit_status('REAL GRASP FAIL at %s step' % name)
                self.state = 'idle'
                return

            self.step_index += 1
            if self.step_index >= len(STEPS):
                self.emit_status(
                    'VISIBLE GRASP COMPLETE: approach -> open -> grasp -> '
                    'close (codes %s)'
                    % '/'.join(str(item) for item in self.codes))
                self.state = 'idle'
            else:
                self.state = 'server'


def main(args=None):
    rclpy.init(args=args)
    node = GraspActionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
