#include "world_symbolic_perception/behaviours/update_kb_behaviour.hpp"
#include <behaviortree_ros2/plugins.hpp>

UpdateKBBehaviour::UpdateKBBehaviour(const std::string& name, const NodeConfig& conf, const RosNodeParams& params)
: SyncActionNode(name, conf), node(params.nh)
{
    this->getInput("kb_update_srv_name", this->kb_update_srv_name);

    RCLCPP_INFO(this->node->get_logger(), "Creating a KB update client for server %s", this->kb_update_srv_name.c_str());
    this->kb_update_client = node->create_client<robot_swiss_knife_msgs::srv::UpdateKB>(this->kb_update_srv_name);
    while (!this->kb_update_client->wait_for_service(1s))
    {
        RCLCPP_INFO(this->node->get_logger(), "Service %s not available, waiting...", this->kb_update_srv_name.c_str());
    }
    RCLCPP_INFO(this->node->get_logger(), "Client for service %s created", this->kb_update_srv_name.c_str());
}

PortsList UpdateKBBehaviour::providedPorts()
{
    return { InputPort<std::string>("kb_update_srv_name"),
             InputPort<std::vector<robot_swiss_knife_msgs::msg::Fluent>>("scene_symbols") };
}

NodeStatus UpdateKBBehaviour::tick()
{
    std::vector<robot_swiss_knife_msgs::msg::Fluent> scene_symbols;
    this->getInput("scene_symbols", scene_symbols);

    ////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Call the service that updates the knowledge base with the contents in scene_symbols
    ////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here
    auto request = std::make_shared<robot_swiss_knife_msgs::srv::UpdateKB::Request>();
    request->operation = robot_swiss_knife_msgs::srv::UpdateKB::Request::INSERT;
    request->fluents = scene_symbols;

    try{
        auto future = kb_update_client->async_send_request(request);

        //wait response
        if(future.wait_for(5s)!=std::future_status::ready){
            kb_update_client->remove_pending_request(future);
            RCLCPP_ERROR(node->get_logger(),"Service timeout");
            return NodeStatus::FAILURE;
        }
        //get reaponse
        auto response = future.get();
        if(response->success){
            RCLCPP_INFO(node->get_logger(), "KB updated successfully!");
        }
        else{
            return NodeStatus::FAILURE;
        }
    }
    
    catch(const std::exception& e){
            RCLCPP_ERROR(node->get_logger(), "Service failed");
            return NodeStatus::FAILURE;
    }
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    return NodeStatus::SUCCESS;
}

CreateRosNodePlugin(UpdateKBBehaviour, "UpdateKBBehaviour");