// 상태 저장과 다시 켰을 때의 복구
#include <string>


#include "translator.h"
#include "translator_internal.h"

using namespace bridge;

void Translator::restore(const json &saved) {
  if (!saved.is_object()) return;
  tank_g_ = whole(saved, "tank_g");
  tank_dirty_ = flag(saved, "tank_dirty");
  if (saved.contains("reports") && saved["reports"].is_array()) reports_ = saved["reports"];
  error_code_ = text(saved, "error_code");

  std::string phase = text(saved, "phase");
  if (saved.contains("meal") && saved["meal"].is_object()) {
    const json &m = saved["meal"];
    meal_.feeding_id = whole(m, "feeding_id").value_or(0);
    meal_.job_id = whole(m, "job_id").value_or(0);
    meal_.tank_before_g = whole(m, "tank_before_g").value_or(0);
    meal_.dispensed_g = whole(m, "dispensed_g").value_or(0);
    meal_.total_g = whole(m, "total_g").value_or(0);
    meal_.left_g = whole(m, "left_g").value_or(0);
    meal_.seen_eaten_g = whole(m, "seen_eaten_g").value_or(0);
    meal_.served_at = text(m, "served_at");
    meal_.eat_started_at = text(m, "eat_started_at");
    meal_.eat_ended_at = text(m, "eat_ended_at");
    if (phase == "dispensing") phase_ = Phase::Dispensing;
    if (phase == "eating") phase_ = Phase::Eating;
    if (phase == "retrieving") phase_ = Phase::Retrieving;
  }
  if (phase == "reporting") phase_ = Phase::Reporting;
  if (phase == "error") phase_ = Phase::Error;
  if (phase_ == Phase::Dispensing) deadline_ = now_ + kDispenseMs;
  if (phase_ == Phase::Retrieving) deadline_ = now_ + kRetrieveMs;
}

void Translator::save() {
  json s = {{"phase", phase_ == Phase::Reporting ? "reporting" : state_name()},
            {"error_code", error_code_},
            {"tank_g", tank_g_ ? json(*tank_g_) : json()},
            {"tank_dirty", tank_dirty_},
            {"reports", reports_},
            {"meal",
             {{"feeding_id", meal_.feeding_id},
              {"job_id", meal_.job_id},
              {"tank_before_g", meal_.tank_before_g},
              {"dispensed_g", meal_.dispensed_g},
              {"total_g", meal_.total_g},
              {"left_g", meal_.left_g},
              {"seen_eaten_g", meal_.seen_eaten_g},
              {"served_at", meal_.served_at},
              {"eat_started_at", meal_.eat_started_at},
              {"eat_ended_at", meal_.eat_ended_at}}}};
  io_.save(s);
}
