// 가짜 STM32와 가짜 서버 사이에 통역기를 넣고 확인한다.
#include <cstdio>
#include <memory>
#include <string>
#include <vector>

#include "translator.h"

static int failures = 0;
#define CHECK(x) \
  do { \
    if (!(x)) { \
      std::printf("%s:%d: %s\n", __FILE__, __LINE__, #x); \
      failures++; \
    } \
  } while (0)

struct World {
  // STM32
  bool answering = true, retrieve_enabled = false;
  std::string state = "idle", dispense_code;
  json tank = nullptr, bowl = 0, total = nullptr, left = nullptr, temp = 24.5;
  int job = 0, dispenses = 0, retrieves = 0, stops = 0;
  std::vector<std::string> to_pi, seen, sent;  // sent: STM32가 답하지 않아도 Pi가 보낸 모든 명령
  int last_id = 0;
  std::string tray;                // 하단 모터가 마지막으로 받은 방향
  std::vector<std::string> trays;  // 받은 방향 전부
  // 펌웨어 test_feeder.c가 확인하는 응답과 같은 모양이다
  json power = json::parse(
      R"({"state":"battery","fault":null,"charge":"idle","out_12v":true,"pd":false,"inhibit":false,)"
      R"("bt_mv":15210,"v12_mv":12030,"v5_mv":5012,"vdda_mv":3298,"retry":0,"uptime_s":123})");
  std::vector<std::string> logs;
  std::string last_reply;

  // 서버
  bool server_up = true, details_missing = false, motor_missing = false, demo = false;
  std::vector<json> admin;  // /admin이 만든 명령. 한 번 가져가면 비운다
  int lose_replies = 0;
  json decision = {{"allowed", true}, {"feeding_id", 41}, {"amount_g", 100}, {"reason", nullptr}};
  std::vector<json> calls;

  json saved;
  int64_t now = 1000;
  int clock = 0, local = 0;
  std::unique_ptr<Translator> t;

  void stm(const std::string &line) {
    json q = json::parse(line);
    CHECK(line.size() < 255);
    sent.push_back(q["cmd"]);
    if (!answering) return;
    std::string cmd = q["cmd"];
    int id = q["id"];
    if (cmd != "hello" && id == last_id) {
      to_pi.push_back(last_reply);
      return;
    }
    seen.push_back(cmd);
    json r = {{"id", id}, {"ok", true}};
    if (cmd == "hello") r["fw"] = "0.1";
    if (cmd == "read") {
      r["tank_g"] = tank;
      r["bowl_g"] = bowl;
      r["temp_c"] = temp;
      r["hum_pct"] = temp.is_null() ? json() : json(48.0);
      r["bowl_home"] = nullptr;
      r["state"] = state;
      r["total_g"] = total;
      r["left_g"] = left;
      r["eaten_g"] = total.is_null() ? json() : json(total.get<int>() - left.get<int>());
    }
    if (cmd == "set_tank") tank = q["g"];
    if (cmd == "power") {
      if (power.is_null())
        r = {{"id", id}, {"ok", false}, {"code", "PDB_ERROR"}};
      else
        r.update(power);
    }
    if (cmd == "stop") stops++;
    if (cmd == "tray") {
      if (state == "idle" || q["dir"] == "stop") {
        tray = q["dir"];
        trays.push_back(tray);
      } else {
        r = {{"id", id}, {"ok", false}, {"code", "BUSY"}};
      }
    }
    if (cmd == "calibrate") CHECK(q["target"] == "bowl" && q["g"] == 200);
    if (cmd == "dispense") {
      CHECK(q["g"] == 100);
      if (!dispense_code.empty()) {
        r = {{"id", id}, {"ok", false}, {"code", dispense_code}};
      } else {
        dispenses++;
        job = id;
        state = "dispensing";
      }
    }
    if (cmd == "retrieve") {
      if (!retrieve_enabled) {
        r = {{"id", id}, {"ok", false}, {"code", "DISABLED"}};
      } else {
        retrieves++;
        job = id;
        state = "retrieving";
      }
    }
    last_id = id;
    last_reply = r.dump();
    to_pi.push_back(last_reply);
  }

  ApiResult api(const std::string &method, const std::string &path, const json &body) {
    ApiResult r;
    if (!server_up) return r;
    calls.push_back({{"method", method}, {"path", path}, {"body", body}});
    if (lose_replies > 0) {
      lose_replies--;
      return r;
    }
    if ((path == "/details" && details_missing) || (path == "/motor-commands" && motor_missing && method == "GET")) {
      r.status = 404;
      r.code = "NOT_FOUND";
      return r;
    }
    r.status = 200;
    r.data = path == "/feed-requests" ? decision : path == "/settings" ? json{{"demo", demo}} : json::object();
    if (path == "/motor-commands" && method == "GET") {
      r.data = {{"commands", admin}};
      admin.clear();
    }
    return r;
  }

  void start() {
    Io io;
    io.send_stm = [this](const std::string &l) { stm(l); };
    io.api = [this](const std::string &m, const std::string &p, const json &b) { return api(m, p, b); };
    io.save = [this](const json &s) { saved = json::parse(s.dump()); };
    io.now_iso = [this] { return "T" + std::to_string(1000 + now / 1000); };
    io.new_local_id = [this] { return "local-" + std::to_string(++local); };
    io.log = [this](const std::string &s) { logs.push_back(s); };
    t = std::make_unique<Translator>(io, 1000 + static_cast<int>(now), saved, now);
    t->on_stm_connected(now);
  }

  void run(int ms) {
    for (; ms > 0; ms -= 100) {
      now += 100;
      auto lines = std::move(to_pi);
      to_pi.clear();
      for (auto &l : lines) t->on_stm_line(l);
      t->tick(now);
    }
  }

  json say(const std::string &line) {
    json out;
    t->on_command(line, [&out](const json &r) { out = r; });
    for (int i = 0; i < 50 && out.is_null(); i++) run(100);
    return out;
  }

  std::string phase() { return say("status")["state"]; }

  void done(int out_g, int total_g) {
    json before = tank;
    tank = tank.get<int>() - out_g;
    bowl = total = left = total_g;
    state = "idle";
    to_pi.push_back(json{{"event", "dispense_done"}, {"id", job}, {"tank_before_g", before}, {"tank_after_g", tank}, {"total_g", total_g}}.dump());
  }

  json last(const std::string &path) {
    for (auto it = calls.rbegin(); it != calls.rend(); ++it)
      if ((*it)["path"] == path) return (*it)["body"];
    return nullptr;
  }
  int count(const std::string &path) {
    int n = 0;
    for (auto &c : calls) n += c["path"] == path;
    return n;
  }

  // 사료통 1000g으로 시작해 배출까지 끝낸 상태
  void serve(int out_g = 100, int total_g = 100) {
    start();
    run(1000);
    CHECK(say("tank 1000")["ok"] == true);
    run(2000);
    CHECK(say("sit")["allowed"] == true);
    run(2000);
    CHECK(phase() == "dispensing");
    done(out_g, total_g);
    run(1000);
    CHECK(phase() == "eating");
  }
};

static void test_whole_meal() {
  World w;
  w.serve();
  json d = w.last("/feedings/41/dispense");
  CHECK(d["result"] == "ok" && d["tank_before_g"] == 1000 && d["tank_after_g"] == 900 && d["dispensed_g"] == 100);
  CHECK(w.last("/status")["state"] == "eating");
  CHECK(w.say("sit")["code"] == "BUSY");
  w.run(5000);
  w.left = 60;
  w.run(3000);
  w.left = 30;
  w.run(5000);
  CHECK(w.say("gone")["ok"] == true);
  w.run(1000);
  json m = w.last("/feedings/41/meal");
  CHECK(m["left_g"] == 30 && m["eaten_g"] == 70);
  CHECK(m["eat_started_at"] < m["eat_ended_at"]);
  CHECK(w.phase() == "idle" && w.last("/status")["state"] == "idle");
  CHECK(w.count("/feedings/41/meal") == 1 && w.dispenses == 1);

  w.run(60000);
  json s = w.last("/storage");
  CHECK(s["tank_weight_g"] == 900 && s["temperature_c"] == 24.5 && s["humidity_pct"] == 48.0);
  CHECK(w.say("status")["demo"] == false);
}

static void test_not_eaten() {
  World w;
  w.serve();
  w.say("gone");
  w.run(1000);
  json m = w.last("/feedings/41/meal");
  CHECK(m["left_g"] == 100 && m["eaten_g"] == 0 && m["eat_started_at"].is_null() && m["eat_ended_at"].is_string());

  World v;  // 1g만 줄어 먹는 것을 못 봤어도 서버가 요구하는 시작 시각은 보낸다
  v.serve();
  v.left = 99;
  v.run(2000);
  v.say("gone");
  v.run(1000);
  CHECK(v.last("/feedings/41/meal")["eat_started_at"].is_string());
}

static void test_retrieve() {
  World w;
  w.retrieve_enabled = true;
  w.serve();
  w.left = 40;
  w.run(2000);
  w.say("gone");
  w.run(3000);
  CHECK(w.phase() == "retrieving" && w.count("/feedings/41/meal") == 0 && w.retrieves == 1);
  w.state = "idle";
  w.to_pi.push_back(json{{"event", "retrieve_done"}, {"id", w.job}, {"total_g", 100}, {"eaten_g", 62}, {"left_g", 38}}.dump());
  w.run(1000);
  CHECK(w.last("/feedings/41/meal")["left_g"] == 38);
  CHECK(w.phase() == "idle");

  World v;  // 끝나지 않으면 멈추고 오류로 알린다. 먹은 양은 보고한다
  v.retrieve_enabled = true;
  v.serve();
  v.say("gone");
  v.run(40000);
  CHECK(v.stops == 1 && v.count("/feedings/41/meal") == 1);
  CHECK(v.last("/status")["error_code"] == "BOWL_POSITION_ERROR");
}

static void test_dispense_fails() {
  World w;
  w.start();
  w.say("tank 1000");
  w.run(2000);
  w.say("sit");
  w.run(2000);
  w.tank = 990;  // 조금 나오다 막혔다
  w.state = "error";
  w.to_pi.push_back(json{{"event", "error"}, {"id", w.job}, {"code", "NO_OUTPUT"}}.dump());
  w.run(1000);
  json d = w.last("/feedings/41/dispense");
  CHECK(d["result"] == "failed" && d["fail_reason"] == "NO_OUTPUT" && d["dispensed_g"] == 10);
  CHECK(w.last("/status")["error_code"] == "DISPENSE_FAILED");
  w.decision = {{"allowed", false}, {"feeding_id", 42}, {"amount_g", nullptr}, {"reason", "DEVICE_ERROR"}};
  CHECK(w.say("sit")["reason"] == "DEVICE_ERROR");
  CHECK(w.last("/feed-requests")["local_reject_reason"] == "DEVICE_ERROR");
  w.say("reset");
  CHECK(w.phase() == "idle");

  World v;
  v.dispense_code = "SENSOR_ERROR";
  v.start();
  v.say("tank 1000");
  v.run(2000);
  v.say("sit");
  v.run(1000);
  CHECK(v.last("/feedings/41/dispense")["result"] == "failed");

  World u;  // 끝나지 않는 배출은 멈춘다
  u.start();
  u.say("tank 1000");
  u.run(2000);
  u.say("sit");
  u.run(60000);
  CHECK(u.stops == 1 && u.last("/feedings/41/dispense")["result"] == "failed");
}

static void test_local_reject() {
  World w;
  w.decision = {{"allowed", false}, {"feeding_id", 42}, {"amount_g", nullptr}, {"reason", "NO_FOOD"}};
  w.start();
  w.run(2000);
  w.say("sit");  // 사료통 무게를 아직 모른다
  CHECK(w.last("/feed-requests")["local_reject_reason"] == "DEVICE_ERROR");
  w.say("tank 5");
  w.run(2000);
  w.say("sit");
  CHECK(w.last("/feed-requests")["local_reject_reason"] == "NO_FOOD");
  w.say("tank 1000");
  w.run(2000);
  w.say("sit");
  CHECK(!w.last("/feed-requests").contains("local_reject_reason"));
  w.bowl = nullptr;  // 로드셀 고장
  w.run(2000);
  w.say("sit");
  CHECK(w.last("/feed-requests")["local_reject_reason"] == "DEVICE_ERROR");
  CHECK(w.dispenses == 0);
}

// 기기가 직접 거절했는데 서버가 허용해도 배출하지 않는다 (사료통 무게를 모를 때 역참조하지 않는다)
static void test_local_reject_overrides_server() {
  World w;  // 기본 decision은 allowed: true
  w.start();
  w.run(2000);
  json r = w.say("sit");  // 사료통 무게를 아직 모른다
  CHECK(r["ok"] == true && r["allowed"] == false && r["reason"] == "DEVICE_ERROR");
  CHECK(w.last("/feed-requests")["local_reject_reason"] == "DEVICE_ERROR");
  CHECK(w.dispenses == 0 && w.phase() == "idle");
  w.say("tank 5");
  w.run(2000);
  r = w.say("sit");
  CHECK(r["allowed"] == false && r["reason"] == "NO_FOOD" && w.dispenses == 0);
}

// 모터·전압을 묶어 서버에 올린다
static void test_details() {
  World w;
  w.start();
  w.run(5000);
  json d = w.last("/details");
  CHECK(d["measured_at"].is_string() && d["stm32"]["connected"] == true && d["stm32"]["fw"] == "0.1");
  CHECK(d["motor"]["state"] == "idle" && d["motor"]["bowl_home"].is_null() && d["motor"]["lower_motor_enabled"].is_null());
  // 12V·5V 레일 전압만 올리고 배터리 전압과 내부 값은 올리지 않는다
  CHECK(d["power"] == json::parse(R"({"state":"battery","fault":null,"out_12v":true,"v12_mv":12030,"v5_mv":5012})"));
  int n = w.count("/details");
  w.run(30000);
  CHECK(w.count("/details") == n);  // 1분에 한 번
  w.power["v12_mv"] = 10800;        // 전원이 바뀌면 바로 보낸다
  w.power["state"] = "fault";
  w.power["fault"] = "12v_uv";
  w.run(3000);
  CHECK(w.count("/details") == n + 1);
  CHECK(w.last("/details")["power"]["fault"] == "12v_uv" && w.last("/details")["power"]["v12_mv"] == 10800);
  w.run(60000);
  CHECK(w.count("/details") == n + 2);

  w.power = nullptr;  // PDB를 못 읽으면 전압을 지어내지 않는다
  w.run(3000);
  CHECK(w.last("/details")["power"].is_null() && w.last("/details")["motor"]["state"] == "idle");

  w.t->on_stm_disconnected();  // STM32가 끊긴 것도 알린다
  w.run(200);
  d = w.last("/details");
  CHECK(d["stm32"]["connected"] == false && d["stm32"]["fw"].is_null() && d["motor"].is_null() && d["power"].is_null());
}

static void test_details_lower_motor_and_old_server() {
  World w;
  w.details_missing = true;  // 서버가 아직 /details를 모른다
  w.serve();
  w.say("gone");  // 하단 모터가 보류라 retrieve는 DISABLED
  w.run(3000);
  CHECK(w.phase() == "idle");
  w.run(60000);
  CHECK(w.last("/details")["motor"]["lower_motor_enabled"] == false);
  CHECK(w.say("status")["server"] == true);  // 404가 서버 연결 상태를 흔들지 않는다
  int refused_logs = 0;
  for (auto &s : w.logs) refused_logs += s.find("/details") != std::string::npos;
  CHECK(refused_logs == 1);  // 로그는 한 번만
  w.details_missing = false;
  w.run(60000);
  CHECK(w.logs.back().find("기기 세부정보를 서버에 올립니다") != std::string::npos);

  World v;  // 하단 모터가 있으면 true
  v.retrieve_enabled = true;
  v.serve();
  v.say("gone");
  v.run(1000);
  v.run(60000);
  CHECK(v.last("/details")["motor"]["lower_motor_enabled"] == true);
}

static void test_server_down() {
  World w;
  w.serve();
  w.left = 20;
  w.run(2000);
  w.server_up = false;
  w.say("gone");
  w.run(20000);
  CHECK(w.phase() == "retrieving" && w.say("sit")["code"] == "BUSY");
  w.start();  // 올리지 못한 채 다시 켜졌다
  w.run(2000);
  w.server_up = true;
  w.run(6000);
  CHECK(w.count("/feedings/41/meal") == 1 && w.last("/feedings/41/meal")["left_g"] == 20);
  CHECK(w.phase() == "idle");

  w.lose_replies = 1;  // 서버는 받았는데 답만 잃었다. 같은 번호로 다시 묻는다
  int before = w.count("/feed-requests");
  CHECK(w.say("sit")["allowed"] == true);
  CHECK(w.count("/feed-requests") == before + 2);
  CHECK(w.calls[w.calls.size() - 1]["path"] == "/status");
  std::vector<std::string> ids;
  for (auto &c : w.calls)
    if (c["path"] == "/feed-requests") ids.push_back(c["body"]["local_id"]);
  CHECK(ids[ids.size() - 1] == ids[ids.size() - 2]);
}

static void test_restart_while_dispensing() {
  World w;
  w.start();
  w.say("tank 1000");
  w.run(2000);
  w.say("sit");
  w.run(1000);
  w.start();  // 프로그램만 다시 켜졌다. STM32는 계속 배출한다
  w.run(3000);
  CHECK(w.phase() == "dispensing" && w.dispenses == 1);
  w.done(100, 100);
  w.to_pi.clear();  // 끝났다는 알림은 놓쳤다
  w.run(3000);
  CHECK(w.phase() == "eating" && w.dispenses == 1);
  CHECK(w.last("/feedings/41/dispense")["dispensed_g"] == 100);
}

static void test_stm_reboot() {
  World w;
  w.serve();
  w.left = 50;
  w.run(2000);
  w.t->on_stm_disconnected();  // 먹는 중 STM32가 다시 켜져 무게를 모두 잊었다
  w.run(1000);
  w.tank = w.total = w.left = nullptr;
  w.bowl = 50;
  w.t->on_stm_connected(w.now);
  w.to_pi.push_back("{\"event\":\"boot\",\"fw\":\"0.1\"}");
  w.run(3000);
  CHECK(w.tank == 900);
  w.bowl = 10;
  w.run(2000);
  w.say("gone");
  w.run(1000);
  CHECK(w.last("/feedings/41/meal")["left_g"] == 10 && w.last("/feedings/41/meal")["eaten_g"] == 90);

  w.t->on_stm_disconnected();  // 끊긴 동안 사료를 채웠다. STM32가 기억하는 옛 값보다 우선한다
  w.say("tank 2000");
  w.t->on_stm_connected(w.now);
  w.run(3000);
  CHECK(w.tank == 2000 && w.say("status")["tank_g"] == 2000);
}

static void test_lost_reply_and_garbage() {
  World w;
  w.start();
  w.say("tank 1000");
  w.run(2000);
  w.say("sit");
  w.to_pi.clear();  // 배출 응답을 잃었다. 같은 id로 다시 보내므로 두 번 나오지 않는다
  w.run(3000);
  CHECK(w.dispenses == 1 && w.phase() == "dispensing");
  for (const char *bad : {"", "{", "[1]", "null", "{\"id\":\"x\"}", "{\"event\":5}", "{\"id\":null,\"ok\":false}", "\xff\xfe"})
    w.t->on_stm_line(bad);
  w.done(100, 100);
  w.run(1000);
  CHECK(w.phase() == "eating");

  w.answering = false;
  w.run(20000);
  CHECK(w.say("status")["stm32"] == false);
  w.answering = true;
  w.run(5000);
  CHECK(w.say("status")["stm32"] == true && w.phase() == "eating");
}

static void test_commands() {
  World w;
  w.start();
  w.run(2000);
  for (const char *bad : {"", "hello", "tank", "tank -1", "tank x", "tank 99999", "sit now", "calibrate", "tray", "tray up", "tray in 5"})
    CHECK(w.say(bad)["code"] == "BAD_COMMAND");
  CHECK(w.say("gone")["code"] == "NOT_EATING");
  CHECK(w.say("tare")["ok"] == true && w.say("calibrate 200")["ok"] == true);
  CHECK(w.say("tray out")["ok"] == true && w.tray == "out");
  CHECK(w.say("tray stop")["ok"] == true && w.tray == "stop");
  w.state = "dispensing";  // STM32가 거절하면 그대로 알려 준다
  CHECK(w.say("tray in")["code"] == "BUSY" && w.tray == "stop");
  w.state = "idle";
  w.say("camera_error");
  CHECK(w.last("/status")["error_code"] == "CAMERA_ERROR");
  w.say("camera_ok");
  CHECK(w.last("/status")["state"] == "idle");
  w.temp = nullptr;  // 온습도를 못 읽으면 지어내지 않고 보내지 않는다
  int before = w.count("/storage");
  w.run(120000);
  CHECK(w.count("/storage") == before);
}

static void test_power() {
  World w;
  w.start();
  w.run(5000);
  json p = w.say("status")["power"];
  CHECK(p == w.power);  // id와 ok는 빼고 그대로 보인다
  auto power_logs = [&w] {
    int n = 0;
    for (auto &s : w.logs) n += s.rfind("전원:", 0) == 0;
    return n;
  };
  CHECK(power_logs() == 1);
  w.power["bt_mv"] = 14900;  // 전압만 바뀌면 로그는 늘지 않는다
  w.run(5000);
  CHECK(w.say("status")["power"]["bt_mv"] == 14900 && power_logs() == 1);
  w.power["state"] = "fault";
  w.power["fault"] = "12v_uv";
  w.power["out_12v"] = false;
  w.run(5000);
  CHECK(power_logs() == 2 && w.logs.back().find("12v_uv") != std::string::npos);

  w.power = nullptr;  // PDB가 빠져도 급식은 된다. 옛 전압은 보여 주지 않는다
  w.say("tank 1000");
  w.run(5000);
  CHECK(w.say("status")["power"].is_null() && power_logs() == 3);
  CHECK(w.say("sit")["allowed"] == true && w.dispenses == 1);

  w.t->on_stm_disconnected();
  CHECK(w.say("status")["power"].is_null());
}


// ---- 시연 모드: 자동으로는 명령을 보내지 않고 /admin에서 누른 것만 보낸다 ----

// STM32로 나가도 되는 것은 센서·연결·사료통 무게 알리기뿐이다
static bool is_sensor_command(const std::string &cmd) {
  return cmd == "hello" || cmd == "read" || cmd == "power" || cmd == "set_tank";
}

static void test_demo_sends_no_motor_commands() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);
  CHECK(w.say("tank 1000")["ok"] == true);
  w.run(2000);

  json r = w.say("sit");  // 카메라가 앉음을 알려도 배출하지 않고 서버에 급식을 요청하지도 않는다
  CHECK(r["ok"] == true && r["allowed"] == false && r["reason"] == "DEMO_MANUAL" && r["feeding_id"] == 0);
  w.run(5000);
  CHECK(w.count("/feed-requests") == 0 && w.dispenses == 0 && w.phase() == "idle");
  CHECK(w.say("gone")["code"] == "NOT_EATING");

  for (const std::string &cmd : w.seen) CHECK(is_sensor_command(cmd));
  CHECK(w.stops == 0 && w.retrieves == 0 && w.trays.empty());
}

// 센서는 시연 모드에서도 그대로 읽고 서버에 올린다
static void test_demo_sensors_still_work() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);
  w.say("tank 1000");
  w.run(70000);
  json s = w.last("/storage");
  CHECK(s["tank_weight_g"] == 1000 && s["temperature_c"] == 24.5 && s["humidity_pct"] == 48.0);
  json d = w.last("/details");
  CHECK(d["stm32"]["connected"] == true && d["power"]["v12_mv"] == 12030 && d["motor"]["state"] == "idle");
  json st = w.say("status");
  CHECK(st["demo"] == true && st["tank_g"] == 1000 && st["temp_c"] == 24.5 && st["hum_pct"] == 48.0 && st["power"]["v5_mv"] == 5012);
  CHECK(w.last("/status")["state"] == "idle");
  w.temp = 31.0;  // 값이 바뀌면 따라간다
  w.run(70000);
  CHECK(w.last("/storage")["temperature_c"] == 31.0);
}

// 시연 모드로 바뀌었을 때 이미 하던 급식도 회수·멈춤을 저절로 보내지 않는다
static void test_demo_switched_on_mid_meal() {
  World w;
  w.retrieve_enabled = true;
  w.serve();  // 일반 모드로 배출까지 끝났다
  w.demo = true;
  w.run(6000);
  w.left = 40;
  w.run(2000);
  w.say("gone");
  w.run(3000);
  CHECK(w.retrieves == 0 && w.stops == 0);  // 회수를 보내지 않는다
  CHECK(w.last("/feedings/41/meal")["left_g"] == 40 && w.phase() == "idle");  // 식사 결과는 올린다

  World v;  // 배출 중에 바뀌어 끝나지 않아도 stop을 저절로 보내지 않는다
  v.start();
  v.say("tank 1000");
  v.run(2000);
  v.say("sit");
  v.run(1000);
  CHECK(v.phase() == "dispensing");
  v.demo = true;
  v.run(60000);
  CHECK(v.stops == 0 && v.last("/feedings/41/dispense")["result"] == "failed");
}

// STM32가 배출에 답하지 않는 사이에 시연 모드가 되면, 답이 끝내 없어도 stop을 저절로 보내지 않는다
static void test_demo_no_stop_after_lost_dispense_reply() {
  World w;
  w.start();
  w.say("tank 1000");
  w.run(2000);
  int fetches = w.count("/settings");
  while (w.count("/settings") == fetches) w.run(100);  // 설정을 막 읽은 직후에 맞춘다. 다음은 5초 뒤
  w.run(2500);
  w.answering = false;
  CHECK(w.say("sit")["allowed"] == true);
  w.demo = true;
  w.run(4000);  // 설정을 다시 읽어 시연 모드가 되고, 그 뒤에 배출 명령이 끝내 답 없이 끝난다
  CHECK(w.say("status")["demo"] == true);
  size_t dispense_lines = 0;
  for (auto &c : w.sent) dispense_lines += c == "dispense";
  CHECK(dispense_lines == 3);  // 다시 보내기까지만
  for (auto &c : w.sent) CHECK(c != "stop");
}

static std::string last_motor_status(World &w, int id) {
  json b = w.last("/motor-commands/" + std::to_string(id));
  return b.is_null() ? "" : b["status"].get<std::string>() + (b.contains("code") ? ":" + b["code"].get<std::string>() : "");
}

// /admin 명령만 STM32로 나가고, 결과는 서버에 올라간다
static void test_demo_admin_commands() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);
  w.say("tank 1000");
  w.run(2000);
  w.admin = {{{"id", 7}, {"action", "tray"}, {"dir", "in"}}, {{"id", 8}, {"action", "tray"}, {"dir", "out"}}};
  w.run(2000);
  CHECK(w.trays == std::vector<std::string>({"in", "out"}));
  CHECK(last_motor_status(w, 7) == "done" && last_motor_status(w, 8) == "done");

  w.admin = {{{"id", 10}, {"action", "dispense"}, {"g", 100}}};  // 배출은 STM32의 기존 순서. 서버 급식 기록은 만들지 않는다
  w.run(2000);
  CHECK(w.dispenses == 1 && last_motor_status(w, 10) == "done" && w.count("/feed-requests") == 0);
  w.done(100, 100);
  w.run(2000);
  CHECK(w.phase() == "idle" && w.count("/feedings/41/dispense") == 0);
  CHECK(w.say("status")["tank_g"] == 900);  // 사료통 무게는 STM32가 센 대로 따라간다

  w.admin = {{{"id", 11}, {"action", "stop"}}};  // 멈춤은 배출·회수와 하단 모터를 함께 세운다
  w.run(2000);
  CHECK(w.stops == 1 && w.tray == "stop" && last_motor_status(w, 11) == "done");

  int polls = w.count("/motor-commands");  // 1초마다 가져온다
  w.run(10000);
  CHECK(w.count("/motor-commands") >= polls + 8 && w.count("/motor-commands") <= polls + 11);
}

// 서버가 잘못 준 값은 STM32로 보내지 않는다
static void test_demo_admin_rejects_bad_values() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);
  w.admin = {{{"id", 1}, {"action", "tray"}, {"dir", "up"}},
             {{"id", 2}, {"action", "tray"}},
             {{"id", 3}, {"action", "dispense"}, {"g", 501}},
             {{"id", 4}, {"action", "dispense"}, {"g", 0}},
             {{"id", 5}, {"action", "dispense"}},
             {{"id", 6}, {"action", "spin"}},
             {{"id", 7}, {"action", "run"}, {"motor", "feeder"}, {"speed", 50}, {"ms", 1000}},  // 펌웨어에 없는 명령
             {{"action", "stop"}}};  // id가 없는 것은 무시
  w.run(2000);
  for (int id = 1; id <= 5; id++) CHECK(last_motor_status(w, id) == "failed:BAD_VALUE");
  CHECK(last_motor_status(w, 6) == "failed:BAD_COMMAND" && last_motor_status(w, 7) == "failed:BAD_COMMAND");
  CHECK(w.trays.empty() && w.dispenses == 0 && w.stops == 0);
}

// 이 기기에는 SG90(칸막이)이 없어 회수는 STM32가 DISABLED로 거절한다. 오류 상태가 되지 않고, 센서와 다른 모터는 그대로다
static void test_demo_admin_without_divider() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);
  w.say("tank 1000");
  w.admin = {{{"id", 20}, {"action", "retrieve"}}};
  w.run(2000);
  CHECK(last_motor_status(w, 20) == "failed:DISABLED" && w.retrieves == 0);
  CHECK(w.phase() == "idle" && w.last("/status")["state"] == "idle" && w.say("status")["stm32"] == true);
  w.admin = {{{"id", 21}, {"action", "tray"}, {"dir", "out"}}, {{"id", 22}, {"action", "dispense"}, {"g", 100}}};
  w.run(2000);
  CHECK(last_motor_status(w, 21) == "done" && last_motor_status(w, 22) == "done");
  w.run(65000);
  CHECK(w.last("/storage")["tank_weight_g"] == 1000 && w.last("/details")["motor"]["lower_motor_enabled"] == false);

  World v;  // 배출 중에 하단 모터는 STM32가 BUSY로 거절한다. 그대로 알려 준다
  v.demo = true;
  v.start();
  v.run(7000);
  v.say("tank 1000");
  v.admin = {{{"id", 30}, {"action", "dispense"}, {"g", 100}}};
  v.run(2000);
  v.admin = {{{"id", 31}, {"action", "tray"}, {"dir", "in"}}};
  v.run(2000);
  CHECK(last_motor_status(v, 31) == "failed:BUSY" && v.trays.empty());
}

static void test_demo_admin_stm_not_answering() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);
  w.answering = false;
  w.admin = {{{"id", 40}, {"action", "tray"}, {"dir", "in"}}};
  w.run(6000);
  CHECK(last_motor_status(w, 40) == "failed:NO_ANSWER");

  World v;  // STM32가 연결되지 않았다
  v.demo = true;
  v.start();
  v.run(7000);
  v.t->on_stm_disconnected();
  v.admin = {{{"id", 41}, {"action", "stop"}}};
  v.run(2000);
  CHECK(last_motor_status(v, 41) == "failed:NO_STM32");
}

// 시연 모드가 아니면 명령을 가져오지도 않고, 가져온 명령도 보내지 않는다
static void test_not_demo_ignores_admin() {
  World w;
  w.start();
  w.run(7000);
  w.admin = {{{"id", 50}, {"action", "tray"}, {"dir", "in"}}};
  w.run(10000);
  CHECK(w.count("/motor-commands") == 0 && w.trays.empty());
  w.demo = true;
  w.run(6000);  // 시연 모드가 켜지면 비로소 가져온다
  CHECK(w.trays == std::vector<std::string>({"in"}));
}

// 시연 모드에서는 기기 세부정보를 1초마다 올리고, 일반 모드는 1분마다다
static void test_demo_details_every_second() {
  World w;
  w.demo = true;
  w.start();
  w.run(7000);  // 시연 모드를 알게 된다
  int n = w.count("/details");
  w.run(10000);
  CHECK(w.count("/details") >= n + 9 && w.count("/details") <= n + 11);
  w.power["v12_mv"] = 11900;
  w.run(1300);  // 값이 바뀌면 1초 남짓 안에 올라간다 (일반 모드는 최대 1분)
  CHECK(w.last("/details")["power"]["v12_mv"] == 11900);

  w.demo = false;  // 시연 모드가 꺼지면 1분 간격으로 돌아간다
  w.run(7000);
  n = w.count("/details");
  w.run(30000);
  CHECK(w.count("/details") == n);
}

// 서버가 아직 모터 명령을 모를 때(404)는 로그를 한 번만 남기고 서버 연결 상태를 흔들지 않는다
static void test_demo_old_server() {
  World w;
  w.demo = true;
  w.motor_missing = true;
  w.start();
  w.run(30000);
  CHECK(w.say("status")["server"] == true);
  int logs = 0;
  for (auto &s : w.logs) logs += s.find("/motor-commands") != std::string::npos;
  CHECK(logs == 1);
}

int main() {
  test_power();
  test_whole_meal();
  test_not_eaten();
  test_retrieve();
  test_dispense_fails();
  test_local_reject();
  test_local_reject_overrides_server();
  test_details();
  test_details_lower_motor_and_old_server();
  test_server_down();
  test_restart_while_dispensing();
  test_stm_reboot();
  test_lost_reply_and_garbage();
  test_commands();
  test_demo_sends_no_motor_commands();
  test_demo_sensors_still_work();
  test_demo_switched_on_mid_meal();
  test_demo_no_stop_after_lost_dispense_reply();
  test_demo_admin_commands();
  test_demo_admin_rejects_bad_values();
  test_demo_admin_without_divider();
  test_demo_admin_stm_not_answering();
  test_not_demo_ignores_admin();
  test_demo_old_server();
  test_demo_details_every_second();
  if (failures == 0) std::printf("모두 통과\n");
  return failures != 0;
}
