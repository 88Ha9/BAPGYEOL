// 서버에 올리기와 가져오기
#include <string>


#include "translator.h"
#include "translator_internal.h"

using namespace bridge;

ApiResult Translator::call(const std::string &method, const std::string &path, const json &body) {
  ApiResult r = io_.api(method, path, body);
  if (r.ok() != server_ok_) {
    server_ok_ = r.ok();
    io_.log(r.ok() ? "서버와 다시 통신합니다"
                   : "서버 " + path + " 실패: " + (r.status ? std::to_string(r.status) + " " + r.code : "연결 안 됨"));
  }
  return r;
}

void Translator::report(const std::string &path, json body) {
  reports_.push_back({{"path", path}, {"body", std::move(body)}});
  next_report_ = 0;
  save();
}

// 결과는 순서대로, 서버가 받을 때까지 올린다.
void Translator::flush_reports() {
  while (!reports_.empty()) {
    const json &r = reports_.front();
    if (!r.is_object() || !r.contains("body") || text(r, "path").empty()) {
      reports_.erase(0);
      continue;
    }
    ApiResult result = call("PATCH", text(r, "path"), r["body"]);
    // 400, 404, 409(이미 보고함)는 다시 보내도 같다
    bool refused = result.status == 400 || result.status == 404 || result.status == 409;
    if (!result.ok() && !refused) {
      next_report_ = now_ + kReportRetryMs;
      return;
    }
    if (refused) io_.log("서버가 " + text(r, "path") + "를 받지 않았습니다: " + result.code);
    reports_.erase(0);
    save();
  }
  settle();
}

void Translator::settle() {
  if (phase_ == Phase::Reporting) set_phase(error_code_.empty() ? Phase::Idle : Phase::Error);
}

void Translator::send_status() {
  next_status_ = now_ + kStatusMs;
  std::string state = state_name();
  json code = optional_text(phase_ == Phase::Error ? error_code_ : "");
  if (phase_ == Phase::Idle && camera_failed_) {
    state = "error";
    code = "CAMERA_ERROR";
  } else if (phase_ == Phase::Idle && !synced_) {
    state = "error";  // 서버에 STM32 연결 오류 코드는 없다
  }
  call("POST", "/status", {{"state", state}, {"error_code", code}});
}

void Translator::send_storage() {
  auto temp = number(last_read_, "temp_c"), hum = number(last_read_, "hum_pct");
  next_storage_ = now_ + kStorageMs;
  if (!temp || !hum || !tank_g_) return;  // 서버는 빈 값을 받지 않는다
  call("POST", "/storage",
       {{"temperature_c", *temp}, {"humidity_pct", *hum}, {"tank_weight_g", *tank_g_}, {"measured_at", io_.now_iso()}});
}

// 기기 세부정보: STM32·모터·전원을 한 번에 묶어 보낸다. 서버가 아직 받지 못해도(404·405) 급식에는 영향이 없다.
// call()을 쓰지 않는다. 이 요청의 실패가 서버 연결 상태(server_ok_)를 흔들면 안 된다.
void Translator::send_details() {
  next_details_ = now_ + (demo_ ? kDetailsDemoMs : kDetailsMs);
  auto num = [](std::optional<int> v) { return v ? json(*v) : json(); };
  auto str = [](const json &j, const char *key) {
    auto it = j.find(key);
    return it != j.end() && it->is_string() ? *it : json();
  };
  auto boolean = [](const json &j, const char *key) {
    auto it = j.find(key);
    return it != j.end() && it->is_boolean() ? *it : json();
  };

  json motor = nullptr, power = nullptr;
  if (synced_ && last_read_.is_object())
    motor = {{"state", str(last_read_, "state")},
             {"bowl_home", boolean(last_read_, "bowl_home")},
             {"lower_motor_enabled", lower_motor_ ? json(*lower_motor_) : json()}};
  if (synced_ && power_.is_object())
    power = {{"state", str(power_, "state")},
             {"fault", str(power_, "fault")},
             {"out_12v", boolean(power_, "out_12v")},
             {"v12_mv", num(whole(power_, "v12_mv"))},
             {"v5_mv", num(whole(power_, "v5_mv"))}};
  json body = {{"measured_at", io_.now_iso()},
               {"stm32", {{"connected", synced_}, {"fw", optional_text(fw_)}}},
               {"motor", motor},
               {"power", power}};

  ApiResult r = io_.api("POST", "/details", body);
  bool refused = r.status == 404 || r.status == 405;
  if (refused && !details_refused_) io_.log("서버가 기기 세부정보(/details)를 받지 않습니다. 서버를 새로 받으세요");
  if (r.ok() && details_refused_) io_.log("기기 세부정보를 서버에 올립니다");
  if (refused || r.ok()) details_refused_ = refused;
}

void Translator::fetch_settings() {
  next_settings_ = now_ + kSettingsMs;
  ApiResult r = call("GET", "/settings", nullptr);
  if (r.ok()) {
    bool demo = flag(r.data, "demo");
    if (demo && !demo_) next_details_ = 0;  // 시연 모드가 되면 1분을 기다리지 않고 바로 1초 간격으로 간다
    demo_ = demo;
  }
}
