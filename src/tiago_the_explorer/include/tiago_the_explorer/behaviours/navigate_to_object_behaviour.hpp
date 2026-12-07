#ifndef NAVIGATE_TO_OBJECT_BEHAVIOUR_HPP
#define NAVIGATE_TO_OBJECT_BEHAVIOUR_HPP

#include <behaviortree_cpp/action_node.h>
#include <behaviortree_ros2/ros_node_params.hpp>
#include <rclcpp/rclcpp.hpp>
#include <tf2_ros/transform_listener.h>
#include <tf2_ros/buffer.h>
#include <tf2/exceptions.h>
#include <geometry_msgs/msg/pose_stamped.hpp>

#include <chrono>
#include <memory>

using namespace BT;

class NavigateToObjectBehaviour : public SyncActionNode
{
public:
    NavigateToObjectBehaviour(const std::string& name, const NodeConfig& conf,
                              const RosNodeParams& params);
    static PortsList providedPorts();

    NodeStatus tick() override;

private:
    rclcpp::Node::SharedPtr node;
    rclcpp::Publisher<geometry_msgs::msg::PoseStamped>::SharedPtr goal_publisher;
    std::unique_ptr<tf2_ros::Buffer> tf_buffer;
    std::shared_ptr<tf2_ros::TransformListener> tf_listener;

    double tolerance = 0.6;
    double timeout_s = 15.0;
};

#endif
