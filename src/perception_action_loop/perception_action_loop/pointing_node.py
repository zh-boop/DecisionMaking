"""Pointing manipulation node for T03 of the final project.

This is the manipulation skill of the perception-action loop. The node
subscribes to the perceived object position and produces a pointing action:
it publishes an arrow marker for visualization and a joint trajectory that
commands the robot arm to point towards the detected object. The arm command
topic is a parameter so it can match the robot's controller configuration.
"""

import math

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import PointStamped, PoseStamped
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
from visualization_msgs.msg import Marker


class PointingNode(Node):
    """Turn a perceived object position into a pointing action."""

    def __init__(self):
        super().__init__('t03_pointing_node')

        self.declare_parameter('target_topic', '/perception/target')
        self.declare_parameter('arm_command_topic', '/arm_controller/command')
        self.declare_parameter('use_arm_command', False)
        self.declare_parameter('point_duration', 2.0)

        target_topic = self.get_parameter('target_topic').value
        self.arm_topic = self.get_parameter('arm_command_topic').value
        self.use_arm_command = bool(self.get_parameter('use_arm_command').value)
        self.duration = float(self.get_parameter('point_duration').value)

        self.target_sub = self.create_subscription(
            PointStamped, target_topic, self.target_callback, 10)
        self.marker_pub = self.create_publisher(Marker, '/pointing/marker', 10)
        self.goal_pub = self.create_publisher(PoseStamped, '/pointing/goal', 10)
        self.status_pub = self.create_publisher(String, '/pointing/status', 10)

        if self.use_arm_command:
            self.arm_pub = self.create_publisher(
                JointTrajectory, self.arm_topic, 10)
        else:
            self.arm_pub = None

        self.latest_target = None
        self.get_logger().info('T03 pointing node ready.')

    def target_callback(self, msg):
        self.latest_target = msg
        x = msg.point.x
        y = msg.point.y
        yaw = math.atan2(y, x)

        self.publish_marker(x, y)
        self.publish_goal(x, y, yaw)
        self.publish_arm_command(yaw)

        status = 'pointing towards object at x=%.2f y=%.2f yaw=%.2f' % (x, y, yaw)
        self.status_pub.publish(String(data=status))
        self.get_logger().info(status)

    def publish_marker(self, x, y):
        """Publish an arrow marker that visualizes the pointing direction."""
        yaw = math.atan2(y, x)
        marker = Marker()
        marker.header.frame_id = self.latest_target.header.frame_id
        marker.header.stamp = self.get_clock().now().to_msg()
        marker.ns = 'pointing'
        marker.id = 0
        marker.type = Marker.ARROW
        marker.action = Marker.ADD
        marker.pose.position.x = 0.0
        marker.pose.position.y = 0.0
        marker.pose.position.z = 0.5
        marker.pose.orientation.z = math.sin(yaw / 2.0)
        marker.pose.orientation.w = math.cos(yaw / 2.0)
        marker.scale.x = math.hypot(x, y)
        marker.scale.y = 0.05
        marker.scale.z = 0.05
        marker.color.a = 1.0
        marker.color.r = 1.0
        marker.color.g = 0.0
        marker.color.b = 0.0
        self.marker_pub.publish(marker)

    def publish_goal(self, x, y, yaw):
        """Publish the pointing target as an end-effector pose."""
        goal = PoseStamped()
        goal.header = self.latest_target.header
        goal.pose.position.x = x
        goal.pose.position.y = y
        goal.pose.position.z = 0.6
        goal.pose.orientation.z = math.sin(yaw / 2.0)
        goal.pose.orientation.w = math.cos(yaw / 2.0)
        self.goal_pub.publish(goal)

    def publish_arm_command(self, yaw):
        """Optionally command the arm with a best-effort joint trajectory."""
        if not self.use_arm_command or self.arm_pub is None:
            return
        trajectory = JointTrajectory()
        trajectory.joint_names = [
            'arm_1_joint', 'arm_2_joint', 'arm_3_joint',
            'arm_4_joint', 'arm_5_joint', 'arm_6_joint', 'arm_7_joint',
        ]
        point = JointTrajectoryPoint()
        point.positions = [0.0, -0.6, 0.0, 1.2, 0.0, max(-0.5, min(0.5, yaw)), 0.0]
        point.time_from_start.sec = int(self.duration)
        trajectory.points = [point]
        self.arm_pub.publish(trajectory)


def main(args=None):
    rclpy.init(args=args)
    node = PointingNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
