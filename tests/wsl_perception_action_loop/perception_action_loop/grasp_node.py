"""Optional grasping node for T03 (+5 bonus).

When the perceived object is close enough, this node publishes a grasp action
for the gripper and a grasp goal pose. The gripper command is best-effort and
configurable through the gripper_command_topic parameter, so it can match the
robot's actual gripper controller without breaking the rest of the loop.
"""

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import PointStamped, PoseStamped
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint


class GraspNode(Node):
    """Trigger a grasp action when an object is within reach."""

    def __init__(self):
        super().__init__('t03_grasp_node')

        self.declare_parameter('target_topic', '/perception/target')
        self.declare_parameter('gripper_command_topic', '/gripper_controller/command')
        self.declare_parameter('use_gripper_command', False)
        self.declare_parameter('grasp_distance', 0.6)

        target_topic = self.get_parameter('target_topic').value
        self.gripper_topic = self.get_parameter('gripper_command_topic').value
        self.use_gripper = bool(self.get_parameter('use_gripper_command').value)
        self.grasp_distance = float(self.get_parameter('grasp_distance').value)

        self.target_sub = self.create_subscription(
            PointStamped, target_topic, self.target_callback, 10)
        self.goal_pub = self.create_publisher(PoseStamped, '/grasp/goal', 10)
        self.status_pub = self.create_publisher(String, '/grasp/status', 10)

        if self.use_gripper:
            self.gripper_pub = self.create_publisher(
                JointTrajectory, self.gripper_topic, 10)
        else:
            self.gripper_pub = None

        self.grasped = False
        self.get_logger().info('T03 grasp node ready (optional +5).')

    def target_callback(self, msg):
        distance = (msg.point.x ** 2 + msg.point.y ** 2) ** 0.5
        if distance > self.grasp_distance:
            if self.grasped:
                self.grasped = False
                self.status_pub.publish(String(data='released'))
            return

        self.grasped = True
        goal = PoseStamped()
        goal.header = msg.header
        goal.pose.position.x = msg.point.x
        goal.pose.position.y = msg.point.y
        goal.pose.position.z = 0.0
        goal.pose.orientation.w = 1.0
        self.goal_pub.publish(goal)

        self.publish_gripper_command()

        status = 'grasp executed at distance %.2f' % distance
        self.status_pub.publish(String(data=status))
        self.get_logger().info(status)

    def publish_gripper_command(self):
        """Close the gripper with a best-effort joint trajectory."""
        if not self.use_gripper or self.gripper_pub is None:
            return
        trajectory = JointTrajectory()
        trajectory.joint_names = [
            'gripper_left_finger_joint', 'gripper_right_finger_joint',
        ]
        point = JointTrajectoryPoint()
        point.positions = [0.0, 0.0]
        point.time_from_start.sec = 1
        trajectory.points = [point]
        self.gripper_pub.publish(trajectory)


def main(args=None):
    rclpy.init(args=args)
    node = GraspNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
