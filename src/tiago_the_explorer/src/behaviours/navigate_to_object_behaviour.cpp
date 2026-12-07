#include "tiago_the_explorer/behaviours/navigate_to_object_behaviour.hpp"
#include <behaviortree_ros2/plugins.hpp>

#include <cmath>
#include <chrono>
#include <thread>

NavigateToObjectBehaviour::NavigateToObjectBehaviour(const std::string& name,
                                                     const NodeConfig& conf,
                                                     const RosNodeParams& params)
: SyncActionNode(name, conf), node(params.nh)
{
    this->goal_publisher = this->node->create_publisher<geometry_msgs::msg::PoseStamped>(
        "/goal_pose", rclcpp::QoS(1).transient_local());
    this->tf_buffer = std::make_unique<tf2_ros::Buffer>(this->node->get_clock());
    this->tf_listener = std::shared_ptr<tf2_ros::TransformListener>(
        new tf2_ros::TransformListener(*this->tf_buffer));
}

PortsList NavigateToObjectBehaviour::providedPorts()
{
    return { InputPort<geometry_msgs::msg::PoseStamped>("goal_pose"),
             InputPort<double>("distance_threshold_m"),
             InputPort<double>("timeout_s") };
}

NodeStatus NavigateToObjectBehaviour::tick()
{
    geometry_msgs::msg::PoseStamped goal;
    this->getInput("goal_pose", goal);
    this->getInput("distance_threshold_m", this->tolerance);
    this->getInput("timeout_s", this->timeout_s);

    goal.header.stamp = this->node->now();
    goal.header.frame_id = "map";
    this->goal_publisher->publish(goal);

    RCLCPP_INFO(this->node->get_logger(), "Sent goal (%.2f, %.2f), wait up to %.1f s",
                goal.pose.position.x, goal.pose.position.y, this->timeout_s);

    // Wait for the robot to get close, but always give up after the timeout so
    // the patrol moves on to the next object even if this goal is unreachable
    // (e.g. an object sitting on a table). This keeps the loop running.
    const auto start = std::chrono::steady_clock::now();
    while (rclcpp::ok())
    {
        double elapsed = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - start).count();

        try
        {
            auto t = this->tf_buffer->lookupTransform("map", "base_link", tf2::TimePointZero);
            double dx = t.transform.translation.x - goal.pose.position.x;
            double dy = t.transform.translation.y - goal.pose.position.y;
            double dist = std::hypot(dx, dy);

            if (dist < this->tolerance)
            {
                RCLCPP_INFO(this->node->get_logger(), "Goal reached, dist=%.2f m", dist);
                return NodeStatus::SUCCESS;
            }
        }
        catch (const tf2::TransformException&)
        {
            // map->base_link may be briefly unavailable; keep waiting.
        }

        if (elapsed >= this->timeout_s)
        {
            RCLCPP_INFO(this->node->get_logger(),
                        "Leg timeout after %.1f s, switching to next object", elapsed);
            return NodeStatus::SUCCESS;
        }

        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    return NodeStatus::FAILURE;
}

CreateRosNodePlugin(NavigateToObjectBehaviour, "NavigateToObjectBehaviour");
