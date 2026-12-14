// STM32의 말(한 줄에 JSON 하나)과 밥결 서버의 말(HTTP API)을 서로 옮긴다.
// 시리얼, HTTP, 파일은 Io로만 쓰므로 하드웨어와 서버 없이 시험할 수 있다.
#pragma once

#include <cstdint>
#include <functional>
#include <optional>
#include <string>

#include <nlohmann/json.hpp>

#include "stm_link.h"

using json = nlohmann::json;

struct ApiResult {
  int status = 0;    // HTTP 상태. 0이면 서버에 연결하지 못했다
  json data;         // 성공했을 때 응답의 data
  std::string code;  // 실패했을 때 서버의 에러 코드
  bool ok() const { return status >= 200 && status < 300; }
};

struct Io {
  std::function<void(const std::string &line)> send_stm;  // 줄 끝의 \n은 붙이는 쪽에서 붙인다
  std::function<ApiResult(const std::string &method, const std::string &path, const json &body)> api;
  std::function<void(const json &state)> save;
  std::function<std::string()> now_iso;  // 2026-12-14T08:12:00+09:00
  std::function<std::string()> new_local_id;
  std::function<void(const std::string &)> log;
};

class Translator {
 public:
  using Reply = StmLink::Reply;

  // first_id: 전에 쓰던 id와 겹치지 않는 값. saved: 전에 save로 저장한 값(처음이면 null)
  Translator(Io io, int first_id, const json &saved, int64_t now_ms);

  void on_stm_connected(int64_t now_ms);
  void on_stm_disconnected();
  void on_stm_line(const std::string &line);
  void on_command(const std::string &line, Reply reply);  // 카메라 프로그램이나 사람이 보낸 명령
  void tick(int64_t now_ms);                              // 0.1초마다 부른다

 private:
  enum class Phase { Idle, Dispensing, Eating, Retrieving, Reporting, Error };

  struct Meal {
    int64_t feeding_id = 0;
    int job_id = 0;  // STM32에 보낸 dispense나 retrieve의 id
    int tank_before_g = 0;
    int dispensed_g = 0;
    int total_g = 0;
    int left_g = 0;
    int seen_eaten_g = 0;  // 지금까지 확인한 가장 많이 먹은 양
    std::string served_at, eat_started_at, eat_ended_at;
  };

  // STM32
  void sync();
  void send_tank();
  void on_read(const json &r);
  void on_event(const json &e);
  void on_power(const json &r);

  // 급식 한 번
  void sit(const Reply &reply);
  void start_dispense(int amount_g);
  void finish_dispense(bool ok, int tank_after_g, std::optional<int> total_g);
  void fail_dispense();
  void update_left(int left_g);
  void start_retrieve();
  void send_direct(const std::string &cmd, const json &fields, Reply reply);
  void finish_meal(const std::string &error);

  // 서버에 보내기
  void report(const std::string &path, json body);
  void flush_reports();
  void settle();
  void send_status();
  void send_storage();
  void send_details();
  void fetch_settings();

  // 시연 모드: /admin에서 누른 모터 명령만 STM32로 보낸다
  void poll_motor_commands();
  void run_motor_command(const json &command);
  void report_motor(int64_t id, bool ok, const std::string &code);
  ApiResult call(const std::string &method, const std::string &path, const json &body);

  void set_phase(Phase phase);
  void save();
  void restore(const json &saved);
  json status_json() const;
  std::string state_name() const;
  int eaten_g() const;

  Io io_;
  int64_t now_;
  StmLink link_;

  bool synced_ = false;  // 연결한 뒤 read까지 한 번 받았다
  json last_read_;
  json power_;                  // Nexus PDB의 전원 상태. 모르면 null
  std::string power_summary_;   // 마지막으로 기록한 상태. 바뀔 때만 다시 기록한다
  std::string fw_;              // hello로 알게 된 STM32 펌웨어 버전
  std::optional<bool> lower_motor_;  // 하단 모터를 쓸 수 있나. retrieve에 답이 와야 안다
  bool details_refused_ = false;     // 서버에 세부정보를 받는 곳이 없다(404·405)
  bool motor_refused_ = false;       // 서버에 모터 명령을 주는 곳이 없다(404·405)

  Phase phase_ = Phase::Idle;
  std::string error_code_;
  bool camera_failed_ = false;
  std::optional<int> tank_g_;
  bool tank_dirty_ = false;  // STM32에 아직 알리지 못한 새 무게
  Meal meal_;
  json reports_ = json::array();  // 서버에 아직 올리지 못한 결과
  int64_t deadline_ = 0;
  bool stopping_ = false;
  bool accepted_ = true;  // STM32가 배출을 시작했다고 답했다

  bool demo_ = false;  // 시연 모드: 자동으로는 모터 명령을 보내지 않고, /admin 명령만 보낸다. 센서는 그대로 읽는다
  bool server_ok_ = true;
  int64_t next_read_ = 0, next_power_ = 0, next_status_ = 0, next_storage_ = 0, next_details_ = 0, next_settings_ = 0, next_report_ = 0, next_motor_ = 0;
};
