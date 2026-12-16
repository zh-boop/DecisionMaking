"""Visual grasping node for T03 (+5 bonus).

Camera detection on /perception/target3d edge-triggers one grasp. The precise
3-D target is then read from Gazebo ground truth (/gazebo/model_states), so the
arm aims at the object's REAL position instead of the noisy depth estimate.
The target is converted into the robot base frame using the robot's own pose
from the same topic; no TF lookup is needed (TIAGo's TF tree does not publish
base_link here).

No moveit_commander is used: that Python API does not exist in ROS 2 Humble.

Five steps:
    open gripper -> arm above object -> arm at object -> close gripper -> lift

VISIBLE GRASP COMPLETE is published on /grasp/action_status only when all five
results are successful. Failures publish an explicit REAL GRASP FAIL instead
of a fake success.
"""

import math
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.time import Time

from control_msgs.action import FollowJointTrajectory
from geometry_msgs.msg import Point, PointStamped, Pose, Quaternion, Twist, Vector3
from moveit_msgs.action import MoveGroup
from moveit_msgs.msg import (BoundingVolume, CollisionObject, Constraints,
                             PositionConstraint)
from shape_msgs.msg import SolidPrimitive
from std_msgs.msg import Bool, Header, String
from std_srvs.srv import Empty
from tf2_geometry_msgs import do_transform_point
from tf2_ros import Buffer, TransformListener
from trajectory_msgs.msg import JointTrajectoryPoint

try:
    from gazebo_msgs.msg import ModelStates
    GAZEBO_MSGS_OK = True
except Exception:
    ModelStates = None
    GAZEBO_MSGS_OK = False

GRIP_JOINTS = ['gripper_left_finger_joint', 'gripper_right_finger_joint']

STEPS = [
    ('gripper', 'open', 'gripper opened'),
    ('arm', 'pre', 'arm moved above object'),
    ('arm', 'grasp', 'arm moved to object'),
    ('gripper', 'close', 'gripper closed'),
    ('arm', 'lift', 'arm lifted object'),
]

MOVE_SUCCESS = 1  # moveit_msgs/MoveItErrorCodes.SUCCESS


def make_grip_goal(position, seconds):
    """Build one gripper FollowJointTrajectory goal."""
    goal = FollowJointTrajectory.Goal()
    goal.trajectory.joint_names = list(GRIP_JOINTS)
    point = JointTrajectoryPoint()
    point.positions = [float(position), float(position)]
    point.time_from_start.sec = int(seconds)
    goal.trajectory.points = [point]
    return goal


class MoveitGraspNode(Node):
    """Plan a real grasp from a Gazebo ground-truth object pose."""

    def __init__(self):
        super().__init__('t03_moveit_grasp_node')

        self.declare_parameter('target_topic', '/perception/target3d')
        self.declare_parameter('status_topic', '/grasp/action_status')
        self.declare_parameter('model_states_topic', '/gazebo/model_states')
        self.declare_parameter('planning_frame', 'base_link')
        self.declare_parameter('move_group', 'arm')
        self.declare_parameter('ee_link', 'arm_tool_link')
        self.declare_parameter('gripper_action',
                               '/gripper_controller/follow_joint_trajectory')
        self.declare_parameter('move_group_action', '/move_group')
        self.declare_parameter('move_group_action_candidates',
                               '/move_group,/move_group/move_group,/move_action')
        self.declare_parameter('grasp_distance', 1.5)
        self.declare_parameter('reset_distance', 2.0)
        self.declare_parameter('pre_grasp_height', 0.15)
        self.declare_parameter('grasp_height', 0.0)
        self.declare_parameter('lift_height', 0.25)
        self.declare_parameter('min_z', 0.45)
        self.declare_parameter('max_z', 1.35)
        self.declare_parameter('position_tolerance', 0.09)
        self.declare_parameter('grasp_tolerance', 0.09)
        self.declare_parameter('tool_offset_z', 0.0)
        self.declare_parameter('planning_time', 10.0)
        self.declare_parameter('gripper_open_position', 0.04)
        self.declare_parameter('gripper_close_position', 0.0)
        self.declare_parameter('gripper_duration', 2.0)
        self.declare_parameter('step_timeout', 40.0)

        # Ground-truth localization (primary). The camera still triggers the
        # grasp, but the target point comes from the simulator's own object
        # pose, which is exact and does not depend on camera extrinsics.
        self.declare_parameter('use_ground_truth', False)
        self.declare_parameter('object_model_names', 'bowl,coke_can,beer')
        self.declare_parameter('robot_model_names',
                               'tiago,robot,omni_base,base_link')
        self.declare_parameter('object_z_offset', 0.03)

        # Primary: genuine camera -> base TF (this is what the user wants).
        self.declare_parameter('use_tf_transform', True)
        self.declare_parameter('camera_optical_frame',
                               'head_front_camera_color_optical_frame')
        self.declare_parameter('tf_wait_attempts', 20)
        self.declare_parameter('tf_wait_step', 0.5)
        # Depth is a rough size estimate; anchor Z on the known table height.
        self.declare_parameter('use_table_height', True)
        self.declare_parameter('table_height', 1.0)
        self.declare_parameter('object_clearance', 0.06)
        self.declare_parameter('depth_to_height_offset', 0.60)
        self.declare_parameter('depth_to_forward_offset', 0.25)
        # Fallback support height used by ray/plane intersection when the head
        # camera has no valid depth (then its reported "distance" is only a
        # size-based estimate). The ray DIRECTION is still reliable, so TF brings
        # the optical centre and point into base_link and the ray is intersected
        # with the horizontal support plane at object_surface_z. This is pure TF
        # geometry -- no fabricated depth, no Gazebo ground-truth pose. When a
        # real depth+info ARE available the full 3D point is used instead.
        self.declare_parameter('object_surface_z', 0.78)
        # Add the table as a collision box to MoveIt's planning scene so the
        # arm plans AROUND it instead of straight through the tabletop. Without
        # this the planner only sees the robot and drives the gripper through
        # the table to reach the object, knocking it away.
        # OFF by default: in this tight side-approach geometry a box around
        # the can either makes planning infeasible (99999) or breaks the
        # trajectory. Enable only if the robot is parked for top-down reach.
        self.declare_parameter('add_table_collision', False)
        # Keep the box clearly BELOW the grasp point so it blocks the arm from
        # dipping under the tabletop without crowding the gripper's approach.
        self.declare_parameter('table_top_z', 0.88)
        self.declare_parameter('table_thickness', 0.10)
        self.declare_parameter('table_size_x', 0.70)
        self.declare_parameter('table_size_y', 0.50)
        # Trust the perception node's full 3D point ONLY when it reports a real
        # measured depth AND real intrinsics. Otherwise fall back to ray/plane
        # geometry below. A size-estimated depth is never trusted for Z.
        self.declare_parameter('trust_real_depth', True)
        # Real depth samples the object's visible top surface, which sits a few
        # cm ABOVE its centre. Closing the gripper at that height can hit the
        # rim and knock the object over instead of grasping it. Lower the grasp
        # point slightly so the fingers close around the body.
        self.declare_parameter('real_depth_z_offset', -0.06)
        self.declare_parameter('depth_valid_topic', '/perception/depth_valid')
        self.declare_parameter('info_valid_topic', '/perception/info_valid')
        # If the resolved target is beyond the arm's comfortable forward reach,
        # drive the omni base forward a little and re-localise, instead of
        # asking MoveIt to plan to an unreachable pose.
        self.declare_parameter('enable_base_advance', True)
        self.declare_parameter('cmd_vel_topic',
                               '/mobile_base_controller/cmd_vel_unstamped')
        self.declare_parameter('arm_forward_reach', 0.70)
        self.declare_parameter('advance_speed', 0.10)
        self.declare_parameter('advance_duration', 1.5)
        self.declare_parameter('max_advance_steps', 4)

        target_topic = self.get_parameter('target_topic').value
        status_topic = self.get_parameter('status_topic').value
        model_topic = self.get_parameter('model_states_topic').value
        self.planning_frame = self.get_parameter('planning_frame').value
        self.move_group_name = self.get_parameter('move_group').value
        self.ee_link = self.get_parameter('ee_link').value
        grip_action = self.get_parameter('gripper_action').value
        move_action = self.get_parameter('move_group_action').value

        self.grasp_distance = float(self.get_parameter('grasp_distance').value)
        self.reset_distance = float(self.get_parameter('reset_distance').value)
        self.pre_height = float(
            self.get_parameter('pre_grasp_height').value)
        self.grasp_height = float(self.get_parameter('grasp_height').value)
        self.lift_height = float(self.get_parameter('lift_height').value)
        self.min_z = float(self.get_parameter('min_z').value)
        self.max_z = float(self.get_parameter('max_z').value)
        self.tolerance = float(
            self.get_parameter('position_tolerance').value)
        self.grasp_tolerance = float(
            self.get_parameter('grasp_tolerance').value)
        self.tool_offset_z = float(
            self.get_parameter('tool_offset_z').value)
        self.planning_time = float(
            self.get_parameter('planning_time').value)
        self.step_timeout = float(
            self.get_parameter('step_timeout').value)

        self.use_ground_truth = bool(
            self.get_parameter('use_ground_truth').value)
        self.object_names = [
            n.strip() for n in
            str(self.get_parameter('object_model_names').value).split(',')
            if n.strip()]
        self.robot_names = [
            n.strip() for n in
            str(self.get_parameter('robot_model_names').value).split(',')
            if n.strip()]
        self.object_z_offset = float(
            self.get_parameter('object_z_offset').value)

        self.use_tf_transform = bool(
            self.get_parameter('use_tf_transform').value)
        self.camera_optical_frame = str(
            self.get_parameter('camera_optical_frame').value)
        self.tf_wait_attempts = int(
            self.get_parameter('tf_wait_attempts').value)
        self.tf_wait_step = float(self.get_parameter('tf_wait_step').value)
        self.use_table_height = bool(
            self.get_parameter('use_table_height').value)
        self.table_height = float(
            self.get_parameter('table_height').value)
        self.object_clearance = float(
            self.get_parameter('object_clearance').value)
        self.object_surface_z = float(
            self.get_parameter('object_surface_z').value)
        self.add_table_collision = bool(
            self.get_parameter('add_table_collision').value)
        self.table_top_z = float(self.get_parameter('table_top_z').value)
        self.table_thickness = float(
            self.get_parameter('table_thickness').value)
        self.table_size_x = float(self.get_parameter('table_size_x').value)
        self.table_size_y = float(self.get_parameter('table_size_y').value)
        self.height_offset = float(
            self.get_parameter('depth_to_height_offset').value)
        self.forward_offset = float(
            self.get_parameter('depth_to_forward_offset').value)
        self.trust_real_depth = bool(
            self.get_parameter('trust_real_depth').value)
        self.real_depth_z_offset = float(
            self.get_parameter('real_depth_z_offset').value)
        self.enable_base_advance = bool(
            self.get_parameter('enable_base_advance').value)
        self.cmd_vel_topic = str(self.get_parameter('cmd_vel_topic').value)
        self.arm_forward_reach = float(
            self.get_parameter('arm_forward_reach').value)
        self.advance_speed = float(self.get_parameter('advance_speed').value)
        self.advance_duration = float(
            self.get_parameter('advance_duration').value)
        self.max_advance_steps = int(
            self.get_parameter('max_advance_steps').value)

        self.grip_goals = {
            'open': make_grip_goal(
                self.get_parameter('gripper_open_position').value,
                self.get_parameter('gripper_duration').value),
            'close': make_grip_goal(
                self.get_parameter('gripper_close_position').value,
                self.get_parameter('gripper_duration').value),
        }

        self.status_pub = self.create_publisher(String, status_topic, 10)
        self.target_sub = self.create_subscription(
            PointStamped, target_topic, self.target_callback, 10)
        self.depth_valid = False
        self.info_valid = False
        self.create_subscription(
            Bool,
            self.get_parameter('depth_valid_topic').value,
            lambda msg: setattr(self, 'depth_valid', bool(msg.data)), 10)
        self.create_subscription(
            Bool,
            self.get_parameter('info_valid_topic').value,
            lambda msg: setattr(self, 'info_valid', bool(msg.data)), 10)
        self.cmd_pub = self.create_publisher(Twist, self.cmd_vel_topic, 10)
        self.advance_steps = 0
        self.advancing_until = None
        self.model_states = None
        if self.use_ground_truth and GAZEBO_MSGS_OK:
            self.model_sub = self.create_subscription(
                ModelStates, model_topic, self.model_states_callback, 10)
            self.get_logger().info('Ground-truth localization on %s'
                                   % model_topic)
        elif self.use_ground_truth:
            self.get_logger().warn(
                'gazebo_msgs unavailable; falling back to camera TF')

        self.grip_client = ActionClient(
            self, FollowJointTrajectory, grip_action)
        candidates = [move_action]
        extra = str(self.get_parameter('move_group_action_candidates').value)
        for name in extra.split(','):
            name = name.strip()
            if name and name not in candidates:
                candidates.append(name)
        self.move_clients = [(name, ActionClient(self, MoveGroup, name))
                             for name in candidates]
        self.move_client = self.move_clients[0][1]
        self.get_logger().info('MoveGroup action candidates: %s'
                               % ', '.join(candidates))

        # The table can enter the planning scene as an octomap from the depth
        # camera and block the arm. Clear it before planning; best-effort only.
        self.clear_octomap_client = self.create_client(
            Empty, '/clear_octomap')

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

        self.state = 'idle'
        self.step_index = 0
        self.pending_trigger = False
        self.near = False
        self.object_msg = None
        self.object_xyz = None
        self.goal_future = None
        self.result_future = None
        self.codes = []
        self.step_start = 0.0
        self.last_wait_log = 0.0

        self.timer = self.create_timer(0.5, self.tick)
        self.get_logger().info('T03 visual grasp node ready (MoveIt 2 action).')
        self.get_logger().info('MoveGroup action: %s' % move_action)
        self.get_logger().info('Planning group=%s ee_link=%s frame=%s'
                               % (self.move_group_name, self.ee_link,
                                  self.planning_frame))

    def emit_status(self, text):
        """Publish and log one grasp status."""
        self.status_pub.publish(String(data=text))
        self.get_logger().info(text)

    def warn_throttled(self, text):
        """Avoid flooding the log while waiting for an action server."""
        now = time.monotonic()
        if now - self.last_wait_log > 3.0:
            self.last_wait_log = now
            states = ', '.join('%s=%s' % (n, c.server_is_ready())
                               for n, c in self.move_clients)
            self.get_logger().warn('%s [%s]' % (text, states))

    def ready_move_client(self):
        """Return the first MoveGroup client whose server is available."""
        for name, client in self.move_clients:
            if client.server_is_ready():
                if self.move_client is not client:
                    self.emit_status('using MoveGroup action: %s' % name)
                    self.move_client = client
                return client
        return None

    def target_callback(self, msg):
        """Edge-trigger one grasp when the detected object is close enough."""
        distance = abs(float(msg.point.z))
        if distance > self.reset_distance:
            if self.near:
                self.near = False
                self.emit_status('target moved away; grasp action re-armed')
            return
        if distance <= self.grasp_distance and not self.near:
            self.near = True
            self.pending_trigger = True
            self.object_msg = msg
            self.emit_status('visual grasp triggered at distance %.2f'
                             % distance)

    def model_states_callback(self, msg):
        """Cache the latest Gazebo model poses."""
        self.model_states = msg

    def find_model(self, candidates):
        """Return (name, pose) of the first model matching a candidate."""
        if self.model_states is None:
            return None, None
        for candidate in candidates:
            for i, name in enumerate(self.model_states.name):
                if candidate == name or candidate in name:
                    return name, self.model_states.pose[i]
        # Log available names once so a mismatch is diagnosable from the file.
        if self.state == 'idle' and self.pending_trigger:
            self.emit_status('no model matched %s; available: %s'
                             % (','.join(candidates),
                                ','.join(list(self.model_states.name)[:20])))
        return None, None

    @staticmethod
    def yaw_from_quaternion(q):
        """Extract yaw from a geometry_msgs Quaternion."""
        return math.atan2(
            2.0 * (q.w * q.z + q.x * q.y),
            1.0 - 2.0 * (q.y * q.y + q.z * q.z))

    def ground_truth_point(self):
        """Read the object's real pose and convert it into the robot base frame.

        Gazebo model poses are expressed in the world frame. Both the object
        and the robot are read from the same message, then the object point is
        rotated/translated into the robot base frame using the robot's yaw.
        This avoids any TF lookup (base_link is not published in this TF tree).
        """
        obj_name, obj_pose = self.find_model(self.object_names)
        if obj_pose is None:
            self.emit_status('REAL GRASP FAIL: no object model found among %s'
                             % ','.join(self.object_names))
            return False
        rob_name, rob_pose = self.find_model(self.robot_names)
        if rob_pose is None:
            self.emit_status('REAL GRASP FAIL: robot model not found among %s'
                             % ','.join(self.robot_names))
            return False

        dx = obj_pose.position.x - rob_pose.position.x
        dy = obj_pose.position.y - rob_pose.position.y
        dz = obj_pose.position.z - rob_pose.position.z
        yaw = self.yaw_from_quaternion(rob_pose.orientation)
        c, s = math.cos(yaw), math.sin(yaw)
        x = c * dx + s * dy
        y = -s * dx + c * dy
        z = dz + self.object_z_offset

        self.emit_status('ground truth %s at world (%.2f, %.2f, %.2f); '
                         'robot %s yaw=%.2f'
                         % (obj_name, obj_pose.position.x,
                            obj_pose.position.y, obj_pose.position.z,
                            rob_name, yaw))
        if not (abs(x) < 3.0 and abs(y) < 2.0 and
                self.min_z < z < self.max_z):
            self.emit_status('REAL GRASP FAIL: ground-truth point outside '
                             'workspace (%.2f, %.2f, %.2f)'
                             % (x, y, z))
            return False
        self.object_xyz = (x, y, z)
        self.emit_status('object in %s: (%.2f, %.2f, %.2f)'
                         % (self.planning_frame, x, y, z))
        return True

    def transform_object(self):
        """Resolve the grasp target, preferring Gazebo ground truth."""
        if self.object_msg is None:
            return False
        if self.use_ground_truth and GAZEBO_MSGS_OK:
            return self.ground_truth_point()

        src_frame = self.object_msg.header.frame_id
        point_msg = PointStamped()
        point_msg.header = self.object_msg.header
        point_msg.point = self.object_msg.point
        if src_frame == self.planning_frame:
            point_msg.header.frame_id = self.camera_optical_frame
            src_frame = self.camera_optical_frame

        if self.use_tf_transform:
            # The TF buffer starts empty. robot_state_publisher needs a moment
            # after launch to publish base_link / the camera optical frame.
            # Poll can_transform first instead of a single lookup that would
            # throw "target_frame does not exist" while the buffer is empty.
            ready = False
            for attempt in range(self.tf_wait_attempts):
                if self.tf_buffer.can_transform(
                        self.planning_frame, src_frame, Time(),
                        timeout=Duration(seconds=self.tf_wait_step)):
                    ready = True
                    break
                self.emit_status('waiting for TF %s -> %s (%d/%d)'
                                 % (src_frame, self.planning_frame,
                                    attempt + 1, self.tf_wait_attempts))
            if not ready:
                frames = ', '.join(self.tf_buffer.all_frames_as_string()
                                   .splitlines()[:12])
                self.emit_status('REAL GRASP FAIL: TF not ready for %s -> %s; '
                                 'known frames: [%s]'
                                 % (src_frame, self.planning_frame, frames))
                return False
            try:
                transform = self.tf_buffer.lookup_transform(
                    self.planning_frame, src_frame, Time())

                # The 3D point's distance is a size-based guess, so do NOT
                # trust its absolute position. Its DIRECTION from the camera
                # optical centre is what the image actually tells us. Bring
                # both the optical centre (origin of src_frame) and the pixel
                # ray into the planning frame with the SAME real TF, then
                # intersect the ray with the horizontal support plane.
                origin_msg = PointStamped()
                origin_msg.header = point_msg.header
                origin_msg.point = Point(x=0.0, y=0.0, z=0.0)
                cam_origin = do_transform_point(origin_msg, transform).point
                point = do_transform_point(point_msg, transform).point

                rx = float(point.x) - float(cam_origin.x)
                ry = float(point.y) - float(cam_origin.y)
                rz = float(point.z) - float(cam_origin.z)
                self.emit_status('TF %s -> %s: cam=(%.2f,%.2f,%.2f) '
                                 'point=(%.2f,%.2f,%.2f) ray=(%.2f,%.2f,%.2f) '
                                 'depth_valid=%s info_valid=%s'
                                 % (src_frame, self.planning_frame,
                                    cam_origin.x, cam_origin.y, cam_origin.z,
                                    point.x, point.y, point.z, rx, ry, rz,
                                    self.depth_valid, self.info_valid))

                # Two localization modes:
                #  (1) REAL depth + REAL intrinsics: the back-projected 3D point
                #      is genuine, so trust its full x/y/z after TF. This is the
                #      cleanest case -- no fabricated depth and no plane guess.
                #  (2) Otherwise the depth is a size-based estimate. Its DISTANCE
                #      is unreliable, but the ray direction (point - optical
                #      centre) is valid. Intersect that ray with the horizontal
                #      support plane at object_surface_z to recover x/y/z.
                use_real = (self.trust_real_depth and self.depth_valid
                            and self.info_valid)
                if use_real:
                    x = float(point.x)
                    y = float(point.y)
                    z = float(point.z) + self.real_depth_z_offset
                    self.emit_status('using REAL depth 3D point (full TF '
                                     'x/y/z trusted, z offset %.2f -> z=%.2f)'
                                     % (self.real_depth_z_offset, z))
                else:
                    if abs(rz) < 1e-4:
                        self.emit_status('REAL GRASP FAIL: ray nearly parallel '
                                         'to support plane (rz=%.4f)' % rz)
                        return False
                    t_hit = (self.object_surface_z - float(cam_origin.z)) / rz
                    if t_hit <= 0.0 or t_hit > 20.0:
                        self.emit_status(
                            'REAL GRASP FAIL: ray does not meet support plane '
                            'z=%.2f (t=%.2f)' % (self.object_surface_z, t_hit))
                        return False
                    x = float(cam_origin.x) + t_hit * rx
                    y = float(cam_origin.y) + t_hit * ry
                    z = self.object_surface_z
                    self.emit_status('ray/plane intersection: t=%.2f '
                                     '(estimated depth ignored)' % t_hit)
                self.emit_status('object in %s: (%.2f, %.2f, %.2f)'
                                 % (self.planning_frame, x, y, z))
                if not (abs(x) < 3.0 and abs(y) < 2.0 and
                        self.min_z < z < self.max_z):
                    self.emit_status('REAL GRASP FAIL: target outside '
                                     'workspace (%.2f, %.2f, %.2f)'
                                     % (x, y, z))
                    return False
                self.object_xyz = (x, y, z)

                # Reach guard: if the target is too far in front of the robot,
                # nudge the omni base forward and ask for a re-detection.
                forward = x  # base_link +x is forward for TIAGo
                if (self.enable_base_advance and
                        forward > self.arm_forward_reach and
                        self.advance_steps < self.max_advance_steps):
                    self.advance_steps += 1
                    self.emit_status(
                        'target forward distance %.2f > reach %.2f; '
                        'advancing base step %d/%d'
                        % (forward, self.arm_forward_reach,
                           self.advance_steps, self.max_advance_steps))
                    self.advance_base()
                    # Do not start the grasp yet; wait for a fresh target.
                    self.pending_trigger = False
                    self.near = False
                    return False
                return True
            except Exception as exc:
                self.emit_status('REAL GRASP FAIL: TF error from %s: %s'
                                 % (src_frame, exc))
                return False

        depth = abs(float(self.object_msg.point.z))
        forward = depth + self.forward_offset
        height = depth + self.height_offset
        self.emit_status('legacy depth mapping x=%.2f z=%.2f'
                         % (forward, height))
        if not self.min_z < height < self.max_z:
            self.emit_status('REAL GRASP FAIL: legacy point outside workspace')
            return False
        self.object_xyz = (forward, float(self.object_msg.point.y), height)
        return True

    def make_move_goal(self, z_offset, name):
        """Build a MoveGroup goal for the detected object position."""
        x, y, z = self.object_xyz
        target_z = min(self.max_z, max(self.min_z, z + z_offset))
        tol = self.grasp_tolerance if name in ('grasp', 'lift') \
            else self.tolerance

        header = Header()
        header.stamp = self.get_clock().now().to_msg()
        header.frame_id = self.planning_frame

        region = BoundingVolume()
        primitive = SolidPrimitive()
        primitive.type = SolidPrimitive.BOX
        primitive.dimensions = [tol * 2.0] * 3
        region.primitives.append(primitive)

        pose = Pose()
        pose.position = Point(x=x, y=y, z=target_z)
        pose.orientation = Quaternion(w=1.0)
        region.primitive_poses.append(pose)

        position = PositionConstraint()
        position.header = header
        position.link_name = self.ee_link
        position.target_point_offset = Vector3(
            x=0.0, y=0.0, z=self.tool_offset_z)
        position.constraint_region = region
        position.weight = 1.0

        goal_constraints = Constraints()
        goal_constraints.name = 'object_grasp_position'
        goal_constraints.position_constraints.append(position)

        goal = MoveGroup.Goal()
        request = goal.request
        request.group_name = self.move_group_name
        request.goal_constraints.append(goal_constraints)
        request.start_state.is_diff = True
        request.num_planning_attempts = 5
        request.allowed_planning_time = self.planning_time
        request.max_velocity_scaling_factor = 0.5
        request.max_acceleration_scaling_factor = 0.5

        goal.planning_options.planning_scene_diff.is_diff = True
        # Tell MoveIt about the tabletop as an obstacle. Without this the
        # planner sees only the robot and happily routes the arm THROUGH the
        # table, which knocks the can away instead of grasping it. The box is
        # expressed in the planning frame (base_link) under the object; its
        # top face sits just below the object so the approach from above stays
        # clear. Mark it with a unique id and remove any same-id object first.
        if self.add_table_collision:
            scene = goal.planning_options.planning_scene_diff
            obj = CollisionObject()
            obj.id = 't03_grasp_table'
            obj.header = header
            obj.operation = CollisionObject.ADD
            prim = SolidPrimitive()
            prim.type = SolidPrimitive.BOX
            prim.dimensions = [self.table_size_x, self.table_size_y,
                               self.table_thickness]
            obj.primitives.append(prim)
            table_pose = Pose()
            table_pose.position = Point(
                x=x, y=y, z=self.table_top_z - self.table_thickness / 2.0)
            table_pose.orientation = Quaternion(w=1.0)
            obj.primitive_poses.append(table_pose)
            scene.world.collision_objects.append(obj)
        goal.planning_options.plan_only = False
        goal.planning_options.look_around = False
        goal.planning_options.replan = False
        self.target_xyz = (x, y, target_z)
        return goal

    def fail(self, text):
        """Report an explicit failure and reset the state machine."""
        self.emit_status('REAL GRASP FAIL: %s' % text)
        self.state = 'idle'
        self.goal_future = None
        self.result_future = None

    def advance_base(self):
        """Begin driving the omni base forward for a short, timed burst."""
        self.advancing_until = time.monotonic() + self.advance_duration
        twist = Twist()
        twist.linear.x = self.advance_speed
        self.cmd_pub.publish(twist)
        self.emit_status('base advancing forward at %.2f m/s for %.1fs'
                         % (self.advance_speed, self.advance_duration))

    def stop_base(self):
        twist = Twist()
        self.cmd_pub.publish(twist)

    def handle_advance(self):
        """Keep publishing forward cmd_vel until the timed burst completes."""
        if self.advancing_until is None:
            return False
        if time.monotonic() < self.advancing_until:
            twist = Twist()
            twist.linear.x = self.advance_speed
            self.cmd_pub.publish(twist)
            return True
        # Burst finished: stop and re-arm detection for a fresh target.
        self.stop_base()
        self.advancing_until = None
        self.near = False
        self.pending_trigger = True
        self.emit_status('base advance finished; re-detecting target')
        return False

    def advance(self):
        """Move to the next grasp step or report completion."""
        self.step_index += 1
        if self.step_index >= len(STEPS):
            x, y, z = self.object_xyz
            self.emit_status(
                'VISIBLE GRASP COMPLETE: object=(%.2f, %.2f, %.2f) '
                'codes %s'
                % (x, y, z,
                   '/'.join(str(item) for item in self.codes)))
            self.state = 'idle'
        else:
            self.state = 'dispatch'

    def check_timeout(self):
        """Abort a step that never completes."""
        if self.step_start <= 0.0:
            return False
        if time.monotonic() - self.step_start > self.step_timeout:
            self.fail('%s step timed out' % STEPS[self.step_index][1])
            return True
        return False

    def tick(self):
        # While a timed base-advance burst is active, keep publishing cmd_vel
        # and defer all grasp logic. Only runs from idle, never mid-grasp.
        if self.advancing_until is not None and self.state == 'idle':
            self.handle_advance()
            return
        if self.state == 'idle':
            if self.pending_trigger:
                self.pending_trigger = False
                if not self.transform_object():
                    # Allow a later detection to retry (e.g. TF was not ready
                    # on the first attempt); otherwise near stays locked.
                    self.near = False
                    return
                self.step_index = 0
                self.codes = []
                self.step_start = time.monotonic()
                self.state = 'dispatch'
                # Remove any octomap (table depth cloud) that could block arm
                # planning, then proceed. Do not wait for the service.
                if self.clear_octomap_client.service_is_ready():
                    self.clear_octomap_client.call_async(Empty.Request())
                    self.emit_status('cleared octomap before arm planning')
                self.emit_status('visual grasp action requested: '
                                 'open -> pre-grasp -> grasp -> close -> lift')
            return

        if self.check_timeout():
            return

        kind, name, label = STEPS[self.step_index]

        if self.state == 'dispatch':
            self.step_start = time.monotonic()
            if kind == 'arm':
                client = self.ready_move_client()
                if client is None:
                    self.warn_throttled('Waiting for /move_group action ...')
                    return
                offsets = {'pre': self.pre_height,
                           'grasp': self.grasp_height,
                           'lift': self.lift_height}
                goal = self.make_move_goal(offsets[name], name)
                self.goal_future = client.send_goal_async(goal)
                self.state = 'arm_goal'
            else:
                if not self.grip_client.server_is_ready():
                    self.warn_throttled('Waiting for gripper action server ...')
                    return
                self.goal_future = self.grip_client.send_goal_async(
                    self.grip_goals[name])
                self.state = 'grip_goal'
            return

        if self.state == 'arm_goal':
            if not self.goal_future.done():
                return
            handle = self.goal_future.result()
            if handle is None or not handle.accepted:
                self.fail('MoveGroup goal rejected')
                return
            self.result_future = handle.get_result_async()
            self.state = 'arm_result'
            return

        if self.state == 'arm_result':
            if not self.result_future.done():
                return
            code = self.result_future.result().result.error_code.val
            if code != MOVE_SUCCESS:
                self.fail('MoveIt planning/execution error_code=%d' % code)
                return
            self.codes.append(0)
            tx, ty, tz = self.target_xyz
            self.emit_status('%s at (%.2f, %.2f, %.2f), error_code=0'
                             % (label, tx, ty, tz))
            self.advance()
            return

        if self.state == 'grip_goal':
            if not self.goal_future.done():
                return
            handle = self.goal_future.result()
            if handle is None or not handle.accepted:
                self.fail('gripper goal rejected')
                return
            self.result_future = handle.get_result_async()
            self.state = 'grip_result'
            return

        if self.state == 'grip_result':
            if not self.result_future.done():
                return
            code = self.result_future.result().result.error_code
            if code != 0:
                self.fail('gripper error_code=%d' % code)
                return
            self.codes.append(code)
            self.emit_status('%s, error_code=0' % label)
            self.advance()


def main(args=None):
    rclpy.init(args=args)
    node = MoveitGraspNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
