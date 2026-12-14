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

void Translator::fetch_settings() {
  next_settings_ = now_ + kSettingsMs;
  ApiResult r = call("GET", "/settings", nullptr);
  if (r.ok()) demo_ = flag(r.data, "demo");
}
