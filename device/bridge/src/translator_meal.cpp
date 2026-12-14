// 급식 한 번: 앉음 → 배출 → 식사 → 회수
#include <algorithm>
#include <cmath>


#include "translator.h"
#include "translator_internal.h"

using namespace bridge;

void Translator::sit(const Reply &reply) {
  if (demo_) {
    // 시연 모드: 급식은 /admin에서 누른 것만 한다. 서버에 급식 요청도 하지 않는다
    io_.log("시연 모드라 앉아도 배출하지 않습니다 (/admin에서 직접 누르세요)");
    reply({{"ok", true}, {"allowed", false}, {"feeding_id", 0}, {"reason", "DEMO_MANUAL"}});
    return;
  }
  if (phase_ != Phase::Idle && phase_ != Phase::Error) {
    reply(refuse("BUSY"));
    return;
  }
  json body = {{"trigger", "sit"}, {"requested_at", io_.now_iso()}, {"local_id", io_.new_local_id()}};
  bool weighs = synced_ && whole(last_read_, "bowl_g") && whole(last_read_, "tank_g") && !tank_dirty_;
  if (phase_ == Phase::Error || camera_failed_ || !weighs)
    body["local_reject_reason"] = "DEVICE_ERROR";
  else if (*tank_g_ < kNoFoodG)
    body["local_reject_reason"] = "NO_FOOD";

  // 서버가 받았는데 응답만 잃었을 수 있다. 같은 local_id로 다시 보내면 한 건만 기록된다
  ApiResult r;
  for (int i = 0; i < 3; i++) {
    r = call("POST", "/feed-requests", body);
    if (r.status != 0 && r.status < 500) break;
  }
  auto feeding_id = whole(r.data, "feeding_id");
  if (!r.ok() || !feeding_id) {
    reply(refuse(r.status == 0 ? "NO_SERVER" : "SERVER_ERROR"));
    return;
  }
  bool allowed = flag(r.data, "allowed");
  auto amount = whole(r.data, "amount_g");
  // 기기가 직접 거절했는데 서버가 허용하더라도 배출하지 않는다. 사료통 무게도 모를 수 있다
  if (allowed && body.contains("local_reject_reason")) {
    io_.log("서버가 허용했지만 기기가 거절한 요청이라 배출하지 않습니다: " + text(body, "local_reject_reason"));
    allowed = false;
  }
  if (allowed && (!amount || !tank_g_)) allowed = false;
  json out = {{"ok", true}, {"allowed", allowed}, {"feeding_id", *feeding_id}};
  if (!allowed) {
    std::string reason = body.contains("local_reject_reason") ? text(body, "local_reject_reason") : text(r.data, "reason");
    out["reason"] = reason;
    io_.log("급식 거절: " + reason);
    reply(out);
    return;
  }
  out["amount_g"] = *amount;
  meal_ = Meal{};
  meal_.feeding_id = *feeding_id;
  meal_.tank_before_g = *tank_g_;
  start_dispense(*amount);
  reply(out);
}

void Translator::start_dispense(int amount_g) {
  io_.log("급식 " + std::to_string(meal_.feeding_id) + "번: " + std::to_string(amount_g) + "g 배출");
  deadline_ = now_ + kDispenseMs;
  stopping_ = accepted_ = false;
  meal_.job_id = link_.next_id();
  set_phase(Phase::Dispensing);  // 보내기 전에 저장한다. 도중에 꺼져도 이어서 처리한다
  int id = meal_.job_id;
  link_.request("dispense", {{"g", amount_g}}, [this, id](const json &r) {
    if (phase_ != Phase::Dispensing || meal_.job_id != id) return;
    accepted_ = flag(r, "ok");
    if (accepted_) return;
    io_.log("배출을 시작하지 못했습니다 " + text(r, "code"));
    if (r.is_null() && !demo_) link_.request("stop", json::object(), [](const json &) {});
    fail_dispense();
  });
}

// 실패해도 나온 만큼은 사료통이 줄었으므로 무게를 다시 읽고 보고한다.
void Translator::fail_dispense() {
  link_.request("read", json::object(), [this](const json &r) {
    if (phase_ != Phase::Dispensing) return;
    finish_dispense(false, whole(r, "tank_g").value_or(meal_.tank_before_g), std::nullopt);
  });
}

void Translator::finish_dispense(bool ok, int tank_after_g, std::optional<int> total_g) {
  int after = std::clamp(tank_after_g, 0, meal_.tank_before_g);
  meal_.dispensed_g = meal_.tank_before_g - after;
  if (meal_.dispensed_g == 0) ok = false;

  json body = {{"result", ok ? "ok" : "failed"},
               {"tank_before_g", meal_.tank_before_g},
               {"tank_after_g", after},
               {"dispensed_g", meal_.dispensed_g}};
  if (!ok) body["fail_reason"] = "NO_OUTPUT";  // 서버가 받는 실패 이유는 이것뿐이다
  if (!tank_dirty_) tank_g_ = after;
  report("/feedings/" + std::to_string(meal_.feeding_id) + "/dispense", body);

  if (!ok) {
    io_.log("배출 실패. reset을 받을 때까지 급식을 멈춥니다");
    error_code_ = "DISPENSE_FAILED";
    set_phase(Phase::Error);
    return;
  }
  meal_.total_g = std::max(total_g.value_or(meal_.dispensed_g), 0);
  meal_.left_g = meal_.total_g;
  meal_.served_at = io_.now_iso();
  io_.log("배출 " + std::to_string(meal_.dispensed_g) + "g, 그릇 전체 " + std::to_string(meal_.total_g) + "g");
  set_phase(Phase::Eating);
}

int Translator::eaten_g() const { return std::max(0, meal_.total_g - meal_.left_g); }

void Translator::update_left(int left_g) {
  left_g = std::max(0, left_g);
  if (left_g == meal_.left_g) return;
  meal_.left_g = left_g;
  if (eaten_g() >= meal_.seen_eaten_g + kEatDropG) {
    meal_.seen_eaten_g = eaten_g();
    meal_.eat_ended_at = io_.now_iso();
    if (meal_.eat_started_at.empty()) meal_.eat_started_at = meal_.eat_ended_at;
    save();
  }
}

void Translator::start_retrieve() {
  if (demo_) {
    // 시연 모드에서는 회수 모터를 저절로 돌리지 않는다. 식사 결과만 올린다
    io_.log("시연 모드라 회수는 건너뜁니다");
    finish_meal("");
    return;
  }
  deadline_ = now_ + kRetrieveMs;
  stopping_ = false;
  int id = link_.next_id();
  meal_.job_id = id;
  save();
  link_.request("retrieve", json::object(), [this, id](const json &r) {
    if (flag(r, "ok"))
      lower_motor_ = true;
    else if (text(r, "code") == "DISABLED")
      lower_motor_ = false;
    if (flag(r, "ok") || phase_ != Phase::Retrieving || meal_.job_id != id) return;
    if (text(r, "code") == "DISABLED") {
      io_.log("하단 모터가 보류라 회수는 건너뜁니다");
      finish_meal("");
    } else if (!r.is_null() || link_.connected()) {
      finish_meal("BOWL_POSITION_ERROR");
    }  // 연결이 끊겼으면 다시 연결된 뒤 sync에서 또 시도한다
  });
}

void Translator::finish_meal(const std::string &error) {
  int server_eaten = std::max(0, meal_.dispensed_g - meal_.left_g);
  // 서버는 먹은 양이 있으면 시작 시각이 꼭 필요하다. 너무 적게 먹어 못 봤으면 배출 시각을 쓴다
  if (meal_.eat_started_at.empty() && server_eaten > 0) meal_.eat_started_at = meal_.served_at;
  if (meal_.eat_ended_at.empty()) meal_.eat_ended_at = io_.now_iso();
  if (std::abs(server_eaten - eaten_g()) > 1)
    io_.log("주의: 전에 남은 밥이 있어 서버가 계산하는 먹은 양(" + std::to_string(server_eaten) +
            "g)이 실제(" + std::to_string(eaten_g()) + "g)와 다릅니다");
  io_.log("식사 끝: 전체 " + std::to_string(meal_.total_g) + "g, 먹은 " + std::to_string(eaten_g()) +
          "g, 남긴 " + std::to_string(meal_.left_g) + "g");
  report("/feedings/" + std::to_string(meal_.feeding_id) + "/meal",
         {{"eat_started_at", optional_text(meal_.eat_started_at)},
          {"eat_ended_at", meal_.eat_ended_at},
          {"eaten_g", eaten_g()},
          {"left_g", meal_.left_g}});
  error_code_ = error;
  // 서버가 결과를 받은 뒤에 상태를 idle로 바꾼다 (서버 문서 7-4)
  phase_ = Phase::Reporting;
  save();
  flush_reports();
}
