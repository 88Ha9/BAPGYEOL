// 시연 모드의 모터 제어: /admin 페이지가 서버에 만든 명령을 가져와 STM32로 보낸다.
// 시연 모드에서 STM32로 가는 모터 명령은 여기서 나가는 것뿐이다 (translator_meal.cpp, translator.cpp의 자동 명령은 막혀 있다).
#include <string>

#include "translator.h"
#include "translator_internal.h"

using namespace bridge;

namespace {

// 서버가 이미 같은 범위를 검사하지만, 모터를 돌리는 쪽이므로 여기서도 다시 본다.
bool in_range(const std::optional<int> &v, int low, int high) { return v && *v >= low && *v <= high; }

}  // namespace

// 서버에서 아직 안 한 명령을 가져온다. 서버는 한 번 준 명령을 다시 주지 않는다.
// call()을 쓰지 않는다. 이 요청의 실패가 서버 연결 상태(server_ok_)를 흔들면 안 된다.
void Translator::poll_motor_commands() {
  next_motor_ = now_ + kMotorPollMs;
  ApiResult r = io_.api("GET", "/motor-commands", nullptr);
  bool refused = r.status == 404 || r.status == 405;
  if (refused && !motor_refused_) io_.log("서버가 모터 명령(/motor-commands)을 주지 않습니다. 서버를 새로 받으세요");
  if (r.ok() && motor_refused_) io_.log("서버에서 모터 명령을 가져옵니다");
  motor_refused_ = refused;
  if (!r.ok()) {
    next_motor_ = now_ + kMotorRetryMs;
    return;
  }
  auto it = r.data.find("commands");
  if (it == r.data.end() || !it->is_array()) return;
  json commands = *it;  // 실행하는 동안 r이 바뀌지 않게 복사한다
  for (const json &c : commands) {
    if (c.is_object()) run_motor_command(c);
  }
}

void Translator::run_motor_command(const json &c) {
  auto id = whole(c, "id");
  if (!id) return;
  std::string action = text(c, "action");

  // 시연 모드가 아니면 한 번 가져온 명령도 보내지 않는다
  if (!demo_) return report_motor(*id, false, "NOT_DEMO");
  // 자동 급식이 돌고 있으면(시연 모드로 막 바뀐 경우) 멈춤만 받는다
  if ((phase_ == Phase::Dispensing || phase_ == Phase::Retrieving) && action != "stop")
    return report_motor(*id, false, "BUSY");

  std::string cmd;
  json fields = json::object();
  if (action == "stop") {
    cmd = "stop";
  } else if (action == "retrieve") {
    cmd = "retrieve";
  } else if (action == "dispense") {
    auto g = whole(c, "g");
    if (!in_range(g, 1, 500)) return report_motor(*id, false, "BAD_VALUE");
    cmd = "dispense";
    fields["g"] = *g;
  } else if (action == "run") {
    std::string motor = text(c, "motor");
    auto speed = whole(c, "speed"), ms = whole(c, "ms");
    if ((motor != "feeder" && motor != "bowl") || !in_range(speed, -100, 100) || *speed == 0 || !in_range(ms, 100, 5000))
      return report_motor(*id, false, "BAD_VALUE");
    cmd = "motor";
    fields = {{"motor", motor}, {"speed", *speed}, {"ms", *ms}};
  } else if (action == "angle") {
    auto deg = whole(c, "deg");
    if (text(c, "motor") != "divider" || !in_range(deg, 0, 180)) return report_motor(*id, false, "BAD_VALUE");
    cmd = "motor";
    fields = {{"motor", "divider"}, {"deg", *deg}};
  } else {
    return report_motor(*id, false, "BAD_COMMAND");
  }

  io_.log("모터 명령 " + std::to_string(*id) + ": " + cmd + " " + fields.dump());
  int64_t command_id = *id;
  link_.request(cmd, fields, [this, command_id, cmd](const json &r) {
    if (cmd == "retrieve") {  // 하단 모터를 쓸 수 있는지는 retrieve에 답이 와야 안다
      if (flag(r, "ok")) lower_motor_ = true;
      else if (text(r, "code") == "DISABLED") lower_motor_ = false;
    }
    if (flag(r, "ok")) return report_motor(command_id, true, "");
    std::string code = r.is_null() ? (link_.connected() ? "NO_ANSWER" : "NO_STM32") : text(r, "code");
    report_motor(command_id, false, code.empty() ? "FAILED" : code);
  });
}

// 결과는 급식 결과와 같은 줄에 세워 두고 서버가 받을 때까지 올린다. "done"은 STM32가 시작했다고 답했다는 뜻이다.
void Translator::report_motor(int64_t id, bool ok, const std::string &code) {
  if (!ok) io_.log("모터 명령 " + std::to_string(id) + " 실패: " + code);
  json body = {{"status", ok ? "done" : "failed"}};
  if (!code.empty()) body["code"] = code;
  report("/motor-commands/" + std::to_string(id), std::move(body));
}
