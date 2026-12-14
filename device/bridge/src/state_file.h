#pragma once

#include <string>

#include <nlohmann/json.hpp>

nlohmann::json load_state(const std::string &path);  // 없거나 깨졌으면 null
bool save_state(const std::string &path, const nlohmann::json &state);
