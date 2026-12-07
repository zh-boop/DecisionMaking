#include "tiago_the_explorer/behaviours/check_exploration_done_behaviour.hpp"
#include <behaviortree_ros2/plugins.hpp>

CheckExplorationDoneBehaviour::CheckExplorationDoneBehaviour(const std::string& name, const NodeConfig& conf, const RosNodeParams& params)
: SyncActionNode(name, conf), node(params.nh)
{
    this->getInput("kb_fluent_assertion_srv_name", this->kb_fluent_assertion_srv_name);

    RCLCPP_INFO(this->node->get_logger(), "Creating a KB fluent assertion retrieval client for server %s", this->kb_fluent_assertion_srv_name.c_str());
    this->kb_fluent_assertion_client = node->create_client<robot_swiss_knife_msgs::srv::GetFluentAssertions>(this->kb_fluent_assertion_srv_name);
    while (!this->kb_fluent_assertion_client->wait_for_service(1s))
    {
        RCLCPP_INFO(this->node->get_logger(), "Service %s not available, waiting...", this->kb_fluent_assertion_srv_name.c_str());
    }
    RCLCPP_INFO(this->node->get_logger(), "Client for service %s created", this->kb_fluent_assertion_srv_name.c_str());

    std::string objects_str;
    this->getInput("objects_to_find", objects_str);
    this->extract_objects_from_str(objects_str);
}

PortsList CheckExplorationDoneBehaviour::providedPorts()
{
    return { InputPort<std::string>("kb_fluent_assertion_srv_name"),
             InputPort<std::string>("objects_to_find") };
}

void CheckExplorationDoneBehaviour::extract_objects_from_str(const std::string &objects_str)
{
    if (this->objects_to_find.size() != 0) return;

    unsigned int current_index = 0;
    for(unsigned int i=0; i<objects_str.size(); i++)
    {
        if (objects_str[i] == ';')
        {
            std::string object = objects_str.substr(current_index, i-current_index);
            this->objects_to_find.push_back(object);
            current_index = i + 1;
        }
        else if (i == objects_str.size()-1)
        {
            std::string object = objects_str.substr(current_index);
            this->objects_to_find.push_back(object);
        }
    }
}

NodeStatus CheckExplorationDoneBehaviour::tick()
{
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Implement the behaviour that checks whether an object has been found.
    //       Feel free to use the above object_found method in your implementation.
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here

    auto request =
        std::make_shared<robot_swiss_knife_msgs::srv::GetFluentAssertions::Request>();
    request->name = "";   

    try
    {
        auto future = this->kb_fluent_assertion_client->async_send_request(request);
        if (future.wait_for(5s) != std::future_status::ready)
        {
            this->kb_fluent_assertion_client->remove_pending_request(future);
            RCLCPP_ERROR(this->node->get_logger(), "GetFluentAssertions timeout");
            return NodeStatus::FAILURE;
        }

        auto response = future.get();
        if (!response) return NodeStatus::FAILURE;

        for (const auto& target : this->objects_to_find)
        {
            bool found = false;
            for (const auto& fluent : response->fluents)
            {
                if (fluent.value == target) { found = true; break; }
                for (const auto& p : fluent.params)
                {
                    if (p.value == target) { found = true; break; }
                }
                if (found) break;
            }

            if (!found)
            {
                RCLCPP_INFO(this->node->get_logger(), "%s not found yet", target.c_str());
                return NodeStatus::FAILURE;
            }
        }
        return NodeStatus::SUCCESS;
    }
    catch (const std::exception& e)
    {
        RCLCPP_ERROR(this->node->get_logger(), "KB query failed: %s", e.what());
        return NodeStatus::FAILURE;
    }


    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
}

CreateRosNodePlugin(CheckExplorationDoneBehaviour, "CheckExplorationDoneBehaviour");