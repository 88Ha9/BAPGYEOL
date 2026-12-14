// translator*.cpp가 함께 쓰는 시간·기준값과 JSON 읽기 도우미
#pragma once

#include <cmath>
#include <cstdint>
#include <optional>
#include <string>

#include <nlohmann/json.hpp>

namespace bridge {

using json = nlohmann::json;

constexpr int64_t kReadMs = 1000;
constexpr int64_t kPowerMs = 2000;
constexpr int64_t kStatusMs = 10000;
constexpr int64_t kStorageMs = 60000;
constexpr int64_t kDetailsMs = 60000;  // 기기 세부정보(모터·전압). 전원 상태가 바뀌면 바로 보낸다
constexpr int64_t kDetailsDemoMs = 1000;  // 시연 모드: 웹의 "추가정보"가 실시간으로 바뀌어 보이게
constexpr int64_t kSettingsMs = 5000;
constexpr int64_t kMotorPollMs = 1000;       // 시연 모드에서 /admin이 만든 명령을 가져오는 간격
constexpr int64_t kMotorRetryMs = 5000;      // 서버가 답하지 않으면 길게 쉰다. 연결 시간 초과가 1초 주기를 막지 않게
constexpr int64_t kReportRetryMs = 5000;
constexpr int64_t kDispenseMs = 45000;  // 트레이를 켜면 STM32가 36초까지 쓸 수 있다
constexpr int64_t kRetrieveMs = 30000;  // 같은 이유로 20초까지
constexpr int64_t kStopMs = 5000;       // stop을 보낸 뒤 결과를 기다리는 시간
constexpr int kNoFoodG = 10;
constexpr int kEatDropG = 2;  // 이만큼 줄면 먹은 것으로 본다
constexpr int kTankMaxG = 20000;

inline std::optional<double> number(const json &j, const char *key) {
  auto it = j.find(key);
  if (it == j.end() || !it->is_number()) return std::nullopt;
  return it->get<double>();
}

inline std::optional<int> whole(const json &j, const char *key) {
  auto v = number(j, key);
  if (!v || std::fabs(*v) > 1e9) return std::nullopt;
  return static_cast<int>(std::lround(*v));
}

inline std::string text(const json &j, const char *key) {
  auto it = j.find(key);
  return it != j.end() && it->is_string() ? it->get<std::string>() : "";
}

inline bool flag(const json &j, const char *key) {
  auto it = j.find(key);
  return it != j.end() && it->is_boolean() && it->get<bool>();
}

inline json optional_text(const std::string &s) { return s.empty() ? json(nullptr) : json(s); }

inline json refuse(const char *code) { return {{"ok", false}, {"code", code}}; }

}  // namespace bridge
